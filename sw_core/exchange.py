"""Observe a single, player-selected token exchange at a time. Confirm exact debits only."""

from dataclasses import dataclass

from sw_core.contracts import Fault, Takeover
from sw_core.cycles import Order, order_allowed, order_updates
from sw_core.exchange_plan import Options, center, close_home, number, one, plan, receivable, recheck
from sw_core.exchange_shelf import Offer, counter, find, offer
from sw_core.foreground import Visit


@dataclass(frozen=True)
class Quote:
    shelf: Offer
    layout: str
    button: tuple[int, ...]
    stock: int | None = None
    total: int | None = None

    def values(self):
        values = self.shelf.values()
        if self.stock is not None:
            values["stock"] = self.stock
        if self.total is not None:
            values["total"] = self.total
        return dict(values, units=1)


def _control(view, key, location, tolerance=5):
    box = one(view, key)
    if box:
        dx, y = view.spec.catalog["geometry"]["quote"][location]
        u, v = center(box)
        if abs(u - view.width // 2 - dx) <= tolerance and abs(v - y) <= 5:
            return box


def _cross(view):
    key, peer = ("cross", "sliderCross") if view.kind == "single" else ("sliderCross", "cross")
    if not view.has(peer):
        return _control(view, key, key)


def _quote(view, before):
    cat = view.spec.catalog
    spec = cat["items"][before.item]
    layout = spec["layout"]
    single = layout == "single"
    if view.kind != layout or before.left <= 0 or not _cross(view):
        return None
    fields = cat["quoteFields"][layout]
    title, price = view.match(fields["title"]), view.match(fields["cost"])
    key = spec["icon"]
    name = cat["quoted"].get(key, cat["titles"][key])
    if (
        not title
        or title[1] != name
        or int(title[2]) != before.pack
        or not price
        or number(price[1]) != before.cost
    ):
        return None
    button = _control(view, "purchase", "purchase" if single else "multiple", 17)
    coins = [(k, b) for k in cat["currencies"] for b in view.boxes("pay" + k)]
    if not button or len(coins) != 1 or coins[0][0] != before.currency or before.currency != spec["currency"]:
        return None
    u, v = center(coins[0][1])
    x, y = center(button)
    if not (90 <= x - u <= 160 and abs(v - y) <= 6 and -93 <= u - view.width // 2 <= -41):
        return None
    if single:
        if before.left != 1 or view.has("slider") or view.match("units"):
            return None
    else:
        units = view.match("units")
        if (
            not units
            or int(units[1]) != 1
            or int(units[2]) != before.left
            or not _control(view, "slider", "slider")
        ):
            return None
    if spec["stock"] == "none":
        if not view.covers("noStock"):
            return None
        return Quote(before, layout, button)
    stock = view.match("stock")
    if not stock or (spec["stock"] == "progress") != bool(stock[2]):
        return None
    return Quote(before, layout, button, int(stock[1]), int(stock[2]) if stock[2] else None)


def _cancel(panel, view, before):
    cross = _cross(view)
    if not cross:
        raise Takeover("UnverifiedCancel")
    panel.act("cancel" + view.kind, lambda v: _cross(v) == cross, restrict=cross)
    if offer(panel.view("shelf"), before.item) != before:
        raise Takeover("ExchangeChanged")


def _verify(before, after):
    if (
        not after
        or after.currency != before.currency
        or after.item != before.item
        or after.corner != before.corner
        or after.quota != before.quota
        or after.pack != before.pack
        or after.used != before.used + 1
        or after.balance != before.balance - before.cost
        or (after.left and (after.icon != before.icon or after.cost != before.cost))
        or (not after.left and after.cost != 0)
    ):
        raise Takeover("UnverifiedExchange")


def _pay(ctx, window, quote, order):
    panel = ctx.panel
    before = quote.shelf
    if not receivable(panel, before.item):
        raise Takeover("UncalibratedOrder")
    ctx.begin_order(before.item)
    try:
        panel.act(
            "buy" + quote.layout,
            lambda v: (
                _quote(v, before) == quote
                and receivable(panel, before.item)
                and order_allowed(ctx, window, order)
            ),
            restrict=quote.button,
        )
        panel.wait("result")
        after = offer(panel.view("shelf"), before.item, previous=before)
        _verify(before, after)
        ctx.finish(
            receipts=ctx.record(
                before.item,
                "exchanged",
                window.due,
                **quote.values(),
                remaining=after.left,
                paid_balance=after.balance,
            ),
            **order_updates(ctx, window, order),
        )
    except Takeover:
        raise
    except Fault as exc:
        raise Takeover("ExchangeInterrupted") from exc
    return after


def _exchange(ctx, options, window, item, limit, balances):
    panel = ctx.panel
    spec = panel.catalog["items"][item]
    view = counter(panel, spec["currency"])
    before = view and find(panel, view, item)
    if not before:
        return recheck(ctx, window, item, "unverified")
    # A tab change may move the controls but cannot restore spent currency.
    if balances.get(before.currency, before.balance) != before.balance:
        raise Takeover("InconsistentExchangeBalance")
    if not before.left:
        ctx.note(item, "exhausted", window.due, **before.values())
        return None
    for _ in range(min(limit, before.left)):
        order = Order(
            item,
            before.currency,
            1,
            before.cost,
            before.balance,
            options.limits[item],
            options.budgets.get(before.currency),
        )
        purchase = options.spend and receivable(panel, item)
        if purchase and not order_allowed(ctx, window, order):
            ctx.note(item, "insufficient", window.due, **before.values())
            return window.due
        kind = panel.act(spec["icon"], lambda v: offer(v, item) == before, restrict=before.icon)
        view = panel.view(kind)
        quote = _quote(view, before)
        if not quote or not purchase:
            _cancel(panel, view, before)
            if not quote:
                ctx.note(item, "mismatch", window.due)
                return window.due
            ctx.note(item, "quoted", window.due, **quote.values())
            return None
        before = _pay(ctx, window, quote, order)
        balances[before.currency] = before.balance
    return None


def visit(ctx: Visit, options: Options):
    window, selected = plan(ctx, options)
    if not selected:
        return window.due
    panel = ctx.panel
    panel.go("home")
    if panel.act("shop", lambda v: bool(one(v, "shop"))) == "entrance":
        panel.act("exchange", lambda v: bool(one(v, "exchange")))
    due = window.due
    balances = {}
    for item, limit in selected.items():
        if stop := _exchange(ctx, options, window, item, limit, balances):
            due = stop
            break
    panel.act("exit", lambda v: bool(one(v, "exit")))
    close_home(panel)
    return due
