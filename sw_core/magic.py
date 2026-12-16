"""Timed shops share a single, purpose-isolated, one-offer checkout."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sw_core import magic_view as visual
from sw_core.contracts import Fault, Takeover
from sw_core.cycles import ManaTrail, Order, order_allowed, order_updates, shop_window
from sw_core.foreground import Visit


@dataclass(frozen=True)
class Options:
    mode: str
    items: tuple[tuple[str, int], ...] = ()
    quote_only: bool = True
    mana_budget: int = 0

    def plan(self, spec):
        catalog = spec.catalog
        if (
            type(self.mode) is not str
            or self.mode not in catalog["shops"]
            or type(self.items) is not tuple
            or type(self.quote_only) is not bool
            or type(self.mana_budget) is not int
            or self.mana_budget < 0
        ):
            raise Takeover("InvalidShopPlan")
        seen = set()
        active = {}
        for pair in self.items:
            if type(pair) is not tuple or len(pair) != 2:
                raise Takeover("InvalidSelection")
            key, limit = pair
            if (
                type(key) is not str
                or key not in catalog["items"]
                or key in seen
                or type(limit) is not int
                or limit < 0
            ):
                raise Takeover("InvalidSelection")
            seen.add(key)
            if limit and self.mode in catalog["items"][key]["shops"] and spec.reads[key].calibrated:
                active[key] = limit
        title = spec.ocr.get(spec.signals[self.mode + "_title"])
        return active if title and title.calibrated else {}


def _open(panel, mode):
    panel.go("home")
    first = panel.view("land")
    initial = visual.pair(first, mode)
    if not initial or first.has("menu"):
        return False

    def same_building(view):
        pair = visual.pair(view, mode)
        return (
            pair
            and not view.has("menu")
            and visual.close_to(visual.center(initial[0]), visual.center(pair[0]), 14)
        )

    panel.act(mode, same_building)
    actual = panel.act("open", lambda v: visual.selected(v, mode, just_picked=True))
    if actual != mode:
        _leave(panel, actual)
        raise Takeover("WrongShop")
    return True


def _leave(panel, mode):
    def clear(view):
        return visual.idle(view) and view.has(mode + "_title") and visual.button(view, "close")

    panel.act("leave", clear)


def _current(ctx, window, remaining):
    spec = ctx.panel.catalog
    seconds = (window.due - ctx.instant()).total_seconds()
    return (
        min(seconds, remaining) > spec["guard_seconds"]
        and abs(seconds - remaining) <= spec["clock_tolerance"]
    )


def _same(ctx, view, window, shelf):
    live, remaining = visual.read(view, shelf.mode)
    return live == shelf and _current(ctx, window, remaining)


def _account(ctx, window):
    cycle = ctx.ledger.cycles.get(ctx.task)
    if cycle and cycle.end > window.start:
        if cycle.start != window.start or cycle.end != int(window.due.timestamp()):
            raise Takeover("ConflictingPeriod")
        return cycle


def _permit(ctx, window, options, order):
    if (
        options.quote_only
        or order.currency != "mana"
        or options.plan(ctx.panel.spec).get(order.item) != order.limit
        or not _receivable(ctx.panel, order.item)
    ):
        return False
    if order.budget is None:
        order = replace(order, budget=options.mana_budget)
    return order.budget == options.mana_budget and order_allowed(ctx, window, order)


def _unpaid(ctx, window, slot):
    receipt = ctx.receipt("slot_" + str(slot))
    return not receipt or receipt.due < int(window.due.timestamp())


def _inspect(ctx, window, shelf, key, slot, icon):
    panel = ctx.panel

    def verify(view):
        return (
            visual.idle(view)
            and visual.stock(view, shelf.places, key).get(slot) == icon
            and _same(ctx, view, window, shelf)
        )

    panel.act(key, verify, restrict=icon)
    detail = panel.view("detail")
    same = _same(ctx, detail, window, shelf)
    return visual.quote(detail, shelf, key, slot) if same else None


def _cancel(ctx, shelf, slot):
    panel = ctx.panel

    def cancellable(view):
        return view.has(shelf.mode + "_title") and visual.dialog(view, shelf.places[slot])

    panel.act("cancel", cancellable)
    after = panel.view(shelf.mode)
    if not visual.idle(after) or visual.read(after, shelf.mode)[0] != shelf:
        raise Takeover("UnconfirmedCancellation")


def _evidence(offer, wallet):
    return dict(
        slot=offer.slot,
        quantity=offer.quantity,
        held=offer.held,
        cost=offer.cost,
        before_min=wallet.low,
        before_max=wallet.high,
        other=wallet.other,
    )


def _settle(ctx, window, shelf, offer, order, trail):
    panel = ctx.panel
    place = shelf.places[offer.slot]
    view = panel.view(shelf.mode)
    after, remaining = visual.read(view, shelf.mode)
    stamp = visual.stamp(view, place)
    if (
        not stamp
        or after.width != shelf.width
        or after.places != shelf.places
        or not shelf.wallet.explains(after.wallet, offer.cost)
        or not _current(ctx, window, remaining)
        or not visual.idle(view)
    ):
        raise Takeover("UnverifiedSale")

    trail.debit(after.wallet.low, after.wallet.high, offer.cost)

    def same_slot(current):
        return (
            visual.idle(current)
            and visual.stamp(current, place) == stamp
            and _same(ctx, current, window, after)
        )

    panel.act("inspect", same_slot, restrict=stamp)
    received = visual.delivery(panel.view("receipt"), shelf, offer)
    if received != offer.held + offer.quantity:
        raise Takeover("UnverifiedShopReceipt")
    panel.act("ack", lambda v: visual.delivery(v, shelf, offer) == received)
    if not same_slot(panel.view(shelf.mode)):
        raise Takeover("UnverifiedShopReturn")
    receipts = ctx.record(
        "slot_" + str(offer.slot),
        "paid_" + offer.item,
        window.due,
        **_evidence(offer, shelf.wallet),
        after_min=after.wallet.low,
        after_max=after.wallet.high,
        received=received,
    )
    ctx.finish(receipts=receipts, **order_updates(ctx, window, order))
    return after


def _receivable(panel, item):
    layout = panel.catalog["items"][item].get("receipt")
    reads = panel.spec.reads
    if not layout or any(
        not field.calibrated for name, field in reads.items() if name not in panel.catalog["items"]
    ):
        return False
    return all(
        key in reads and reads[key].calibrated
        for key in (
            item,
            "price_prompt",
            "price_check",
            layout + "_title",
            layout + "_received",
            layout + "_total",
        )
    )


def _checkout(ctx, window, options, shelf, offer, order, trail=None):
    if not (
        shelf.mode == options.mode
        and order.item == offer.item
        and order.units == 1
        and order.balance == shelf.wallet.low
        and order.cost == offer.cost
        and options.plan(ctx.panel.spec).get(order.item) == order.limit
        and _receivable(ctx.panel, offer.item)
    ):
        raise Takeover("UnboundOrder")

    def verify(view):
        return (
            visual.quote(view, shelf, offer.item, offer.slot) == offer
            and _same(ctx, view, window, shelf)
            and _unpaid(ctx, window, offer.slot)
            and _permit(ctx, window, options, order)
        )

    def authorize(view):
        remaining = visual.payment(view, shelf, offer)
        return (
            remaining is not None
            and _current(ctx, window, remaining)
            and _unpaid(ctx, window, offer.slot)
            and _permit(ctx, window, options, order)
        )

    trail = trail or ManaTrail()
    trail.before(shelf.wallet.low, shelf.wallet.high)
    ctx.begin_order(f"{offer.item}/{offer.slot}")
    try:
        ctx.panel.act("pay", verify)
        ctx.panel.act("approve", authorize)
        return _settle(ctx, window, shelf, offer, order, trail)
    except Takeover:
        raise
    except Fault as exc:
        raise Takeover("ShopPurchaseInterrupted") from exc


def _scan(ctx, options, plan, window, shelf):
    panel = ctx.panel
    trail = ManaTrail()
    for key, limit in plan.items():
        cycle = _account(ctx, window)
        left = limit - (cycle.counts.get(key, 0) if cycle else 0)
        if left <= 0:
            continue
        view = panel.view(shelf.mode)
        if not visual.idle(view) or not _same(ctx, view, window, shelf):
            return
        expected_held = None
        for slot, icon in sorted(visual.stock(view, shelf.places, key).items()):
            if left <= 0:
                break
            if not _unpaid(ctx, window, slot):
                continue
            offer = _inspect(ctx, window, shelf, key, slot, icon)
            if not offer or (expected_held is not None and offer.held != expected_held):
                _cancel(ctx, shelf, slot)
                ctx.note("quote_" + key, "unverified", slot=slot)
                return
            order = Order(key, "mana", 1, offer.cost, shelf.wallet.low, limit, options.mana_budget)
            preview = options.quote_only or not _receivable(panel, key)
            if not preview and _permit(ctx, window, options, order):
                # Keep the quoted amount and item across power loss as well as the pending intent.
                ctx.note("quote_" + key, "verified", window.due, **_evidence(offer, shelf.wallet))
                shelf = _checkout(ctx, window, options, shelf, offer, order, trail)
                expected_held = offer.held + offer.quantity
            else:
                _cancel(ctx, shelf, slot)
                status = "quoted" if preview else "blocked"
                ctx.note("quote_" + key, status, window.due, **_evidence(offer, shelf.wallet))
                if not preview:
                    return
            left -= 1


def visit(ctx: Visit, options: Options) -> datetime:
    panel = ctx.panel
    plan = options.plan(panel.spec)
    if not plan:
        return ctx.midnight
    mode = options.mode
    if not _open(panel, mode):
        return ctx.instant() + timedelta(minutes=10)
    initial = panel.view(mode)
    if not visual.idle(initial):
        raise Takeover("UnexpectedSelection")
    shelf, remaining = visual.read(initial, mode)
    window = shop_window(ctx, remaining, panel.catalog["shops"][mode]["period"])
    if _current(ctx, window, remaining):
        _scan(ctx, options, plan, window, shelf)
    _leave(panel, mode)
    return max(window.due, ctx.instant() + timedelta(seconds=1))
