"""Server calendar and purpose-isolated, compare-and-swap purchasing receipts."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core.contracts import Takeover
from sw_core.state import Cycle

_MILLION = 1_000_000


def mana_bounds(value, compact):
    """Without proof of rounding vs truncation, authorize only from the conservative floor."""
    if compact:
        return max(value - 1, 0) * _MILLION, (value + 1) * _MILLION - 1
    return value, value


def mana_debit(before, after, cost):
    """The same display unit and rounding rule apply on both sides of the transaction."""
    low, high = before
    floor, ceiling = after
    if not (0 < cost <= low and low - cost <= ceiling and floor <= min(low, high - cost)):
        return False
    if low != high and floor != ceiling:
        # Two independent expanded intervals alone could admit an impossible extra million.
        return abs((high - ceiling) - cost) < _MILLION
    return True


class ManaTrail:
    """Intersect feasible opening balances during one uninterrupted visit only."""

    def __init__(self):
        self.spent = 0
        self.last = None
        self.bounds = None
        self.compact = None

    @staticmethod
    def _intersect(previous, low, high):
        if previous is not None:
            low, high = max(low, previous[0]), min(high, previous[1])
        if high < low:
            raise Takeover("InconsistentWallet")
        return low, high

    def before(self, low, high):
        if self.last is not None and self.last != (low, high):
            raise Takeover("InconsistentWallet")
        self.bounds = self._intersect(self.bounds, low + self.spent, high + self.spent)
        if low != high:
            # All readings use the same rounding rule. In display coordinates
            # each bucket spans exactly one million, even if the offset is unknown.
            end = high + self.spent
            self.compact = self._intersect(self.compact, end - _MILLION + 1, end)
        self.last = low, high

    def debit(self, low, high, cost):
        if self.last is None or not mana_debit(self.last, (low, high), cost):
            raise Takeover("InconsistentWallet")
        self.spent += cost
        self.last = None
        self.before(low, high)


@dataclass(frozen=True)
class Window:
    start: int
    due: datetime


def _month(day, step):
    year, month = divmod(day.month - 1 + step, 12)
    return day.replace(year=day.year + year, month=month + 1)


def calendar_window(now: datetime, kind: str) -> Window:
    if now.utcoffset() is None:
        raise Takeover("MissingTimezone")
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "weekly":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=7)
    elif kind in ("monthly", "tower"):
        start = today.replace(day=1) if kind == "monthly" else today.replace(day=15, hour=13)
        if start > now:
            start = _month(start, -1)
        end = _month(start, 1)
    else:
        raise Takeover("InvalidPeriod")
    return Window(int(start.timestamp()), end)


def shop_window(ctx, remaining: int, period: int) -> Window:
    """Read seconds from the shelf. Pin the expiry so OCR jitter cannot reset a budget."""
    ctx.check()
    now = ctx.instant()
    if type(remaining) is not int or type(period) is not int or not 0 < remaining <= period:
        raise Takeover("InvalidShopClock")
    stamp = int(now.timestamp())
    end = stamp + remaining
    previous = ctx.ledger.shop_refresh.get(ctx.task, 0)
    if previous:
        if previous > stamp:
            if abs(previous - end) > 8:
                raise Takeover("ChangedShopClock")
            end = previous
        elif end - previous < period - 8:
            # A late read of the expired stock must not count as a new shelf.
            raise Takeover("StaleShopClock")
        else:
            # The shelf can roll over a second before our pinned local time.
            # Keep successive windows disjoint, also after process restarts.
            end = max(end, previous + period)
    if end != previous:
        ctx.save(shop_refresh={**ctx.ledger.shop_refresh, ctx.task: end})
    return Window(end - period, datetime.fromtimestamp(end, now.tzinfo))


@dataclass(frozen=True)
class Order:
    """One fully verified purchase. Units count offers, not their pack contents."""

    item: str
    currency: str
    units: int
    cost: int
    balance: int
    limit: int
    budget: int | None = None


def _account(ctx, window, order):
    ctx.check()
    now = ctx.instant()
    if window.due.utcoffset() is None or not window.start <= now.timestamp() < window.due.timestamp():
        raise Takeover("ExpiredQuote")
    if (
        not all(isinstance(v, str) and 0 < len(v.strip()) <= 128 for v in (order.item, order.currency))
        or any(type(n) is not int or n < 0 for n in (order.units, order.cost, order.balance, order.limit))
        or (order.budget is not None and (type(order.budget) is not int or order.budget < 0))
        or not order.units
        or not order.cost
    ):
        raise Takeover("InvalidOrder")
    current = ctx.ledger.cycles.get(ctx.task)
    end = int(window.due.timestamp())
    if ctx.ledger.shop_refresh.get(ctx.task, end) != end:
        raise Takeover("ConflictingShopClock")
    if current is None or current.end <= window.start:
        return Cycle(window.start, end)
    if current.start != window.start or current.end != end:
        raise Takeover("ConflictingPeriod")
    return current


def _approved(ctx, cycle, order):
    spent = cycle.spent.get(order.currency, 0)
    if order.cost > order.balance or cycle.counts.get(order.item, 0) + order.units > order.limit:
        return False
    # An explicit zero removes the optional cap. Missing token authority is still a denial.
    if order.budget and spent + order.cost > order.budget:
        return False
    if order.currency == "mana":
        initial = order.balance if cycle.opening_mana is None else cycle.opening_mana
        return ctx.policy.permits_mana(order.balance, order.cost) and ctx.policy.permits_mana(
            initial, order.cost, spent
        )
    return order.budget is not None


def order_allowed(ctx, window: Window, order: Order) -> bool:
    """Call once before reserving and again on the exact controller input frame."""
    if ctx.ledger.pending:
        ctx.authorize_order()
    return _approved(ctx, _account(ctx, window, order), order)


def order_updates(ctx, window: Window, order: Order):
    """Merge into Visit.finish only after UI confirmation. Keep pending across any ambiguity."""
    if not ctx.ledger.pending:
        raise Takeover("MissingIntent")
    cycle = _account(ctx, window, order)
    if not _approved(ctx, cycle, order):
        raise Takeover("UnapprovedOrder")
    opening = cycle.opening_mana
    if opening is None and order.currency == "mana":
        opening = order.balance
    counts = {**cycle.counts, order.item: cycle.counts.get(order.item, 0) + order.units}
    paid = {**cycle.spent, order.currency: cycle.spent.get(order.currency, 0) + order.cost}
    updated = Cycle(cycle.start, cycle.end, counts, paid, opening)
    return {"cycles": {**ctx.ledger.cycles, ctx.task: updated}}
