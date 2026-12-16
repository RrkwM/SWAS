"""Read a selected scouting offer and leave without issuing an uncalibrated launch."""

from dataclasses import dataclass

from sw_core import scout_ui as ui
from sw_core.contracts import Screen, Takeover, UnknownPage
from sw_core.scout_ticket import Inspection, idle
from sw_core.vision import Reader


@dataclass(frozen=True)
class Options:
    target: str = "Unset"
    hours: int = 2
    quote_only: bool = True
    override_luck: bool = False
    energy_budget: int = 0


@dataclass(frozen=True)
class Offer:
    hours: int
    price: int
    runs: int
    bolt: tuple[int, ...]
    selected: bool


@dataclass(frozen=True)
class Quote:
    target: str
    floor: str
    offers: tuple[Offer, ...]

    def option(self, hours):
        return next(o for o in self.offers if o.hours == hours)


def _entry(view):
    # Gate controls follow the right edge, the subsequent dialog follows the center.
    x, y, w, h = ui.one(view, "gate")
    left, top, width, height = ui.one(view, "repeat")
    right, row, _, depth = ui.one(view, "move")
    return left + width < x < x + w < right and max(top, row) < y + h // 2 < min(top + height, row + depth)


def _wallet(panel, view):
    fields = Reader(panel.device.manifest.battle, view.frame).meters()
    return Screen("panel", fields).require(pool="normal")


def _read(view, key, box=None):
    if view.spec.reads[key].calibrated:
        value = view.match(key, box)
        if value:
            return value
    raise Takeover("MissingScoutEvidence")


def quote(view, target):
    """Bind each label, cost and count to the energy icon of the same card."""
    meta = view.spec.catalog
    title = _read(view, "stage")
    floor = meta["floors"].get(title[2])
    if not floor or meta["titles"].get(title[1]) != target or not ui.selected(view, ui.row_for(view, target)):
        raise Takeover("WrongScoutTarget")
    ui.centered(view, "launch")
    mark = ui.one(view, "check")
    bolts = sorted(view.boxes("bolt"))
    if len(bolts) != len(meta["hours"]):
        raise Takeover("AmbiguousScoutQuote")
    offers = []
    for hours, region, bolt in zip(meta["hours"], meta["offers"], bolts, strict=True):
        if not ui.inside(view.width, region, bolt):
            raise Takeover("MisplacedCurrency")
        selected = ui.inside(view.width, region, mark)
        label = _read(view, "duration", bolt)
        # Only the selected digit may be covered. Require its visible
        # strokes and check edge on the same card if OCR saw just the unit.
        if label[1]:
            if int(label[1]) != hours:
                raise Takeover("AmbiguousDuration")
        else:
            glyph = meta["covered_digits"].get(str(hours))
            if not selected or not glyph or not ui.inside(view.width, region, ui.one(view, glyph)):
                raise Takeover("AmbiguousDuration")
        price = int(_read(view, "price", bolt)[0])
        runs = int(_read(view, "runs", bolt)[1])
        if (
            price != int(_read(view, "price_check", bolt)[0])
            or runs != int(_read(view, "runs_check", bolt)[1])
            or (offers and (price <= offers[-1].price or runs <= offers[-1].runs))
        ):
            raise Takeover("ConflictingScoutQuote")
        offers.append(Offer(hours, price, runs, bolt, selected))
    if sum(o.selected for o in offers) != 1:
        raise Takeover("MissingDuration")
    return Quote(target, floor, tuple(offers))


def _choose(panel, options):
    before = quote(panel.view("list"), options.target)
    offer = before.option(options.hours)
    if not offer.selected:
        x, y, w, h = offer.bolt

        def same(view):
            return quote(view, options.target) == before and ui.one(view, "choice") == offer.bolt

        panel.act("choose", same, restrict=(x - 5, y - 5, w + 10, h + 10))
    after = quote(panel.view("list"), options.target)
    chosen = after.option(options.hours)
    if (
        before.floor != after.floor
        or not chosen.selected
        or [(o.hours, o.price, o.runs) for o in before.offers]
        != [(o.hours, o.price, o.runs) for o in after.offers]
    ):
        raise Takeover("UnconfirmedScoutQuote")
    return after


def _close_quote(ctx, options, ticket, reviewed):
    """Only the list's own X can be tried twice. Reprove the entire offer before a second tap."""
    panel = ctx.panel

    def same(view):
        return (
            ticket.check(ctx, options)
            and ui.centered(view, "detail_x")
            and quote(view, options.target) == reviewed
        )

    try:
        panel.act("back", same)
    except UnknownPage:
        current = panel.view("list", "panel")
        if current.kind == "panel":
            return
        if not same(current):
            raise Takeover("ChangedScoutOffer") from None
        panel.act("back", same)


def _price(ctx, options, ticket):
    p = ctx.panel
    p.go("portal")
    p.act("open", lambda v: ticket.check(ctx, options) and _entry(v))
    balance = _wallet(p, p.view("panel"))
    ticket.balance(balance)
    p.act("browse", lambda v: ui.centered(v, "area") and _wallet(p, v) == balance)
    status = ui.find(p, options.target)
    offer = None
    if status == "selected":
        reviewed = _choose(p, options)
        offer = reviewed.option(options.hours)
        _close_quote(ctx, options, ticket, reviewed)
    else:
        ui.back(p)
    after = _wallet(p, p.view("panel"))
    p.act("close", lambda v: ui.centered(v, "close") and _wallet(p, v) == after)
    due = ui.recheck(ctx)
    ticket.receipt(ctx, options, balance, after, status, due, offer=offer)
    return due


def visit(ctx, options: Options):
    idle(ctx, "scout", options)
    if (
        type(options.hours) is not int
        or options.hours not in ctx.panel.catalog["hours"]
        or type(options.override_luck) is not bool
    ):
        raise Takeover("InvalidScoutPlan")
    if options.target == "Unset":
        return ui.recheck(ctx)
    repeat = ui.open_repeat(ctx)
    ui.close_repeat(ctx, repeat)
    luck = repeat.number("luck")
    if luck and not options.override_luck:
        due = ui.recheck(ctx)
        ctx.note(options.target, "waiting_luck", due, luck=luck)
        return due
    return _price(ctx, options, Inspection.open(ctx, options, repeat))
