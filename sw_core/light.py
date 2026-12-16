"""Small daily shortfalls. One paid input at a time, followed by a full list rescan."""

from dataclasses import dataclass

from sw_core.contracts import Takeover
from sw_core.foreground import View, Visit
from sw_core.state import MissionRow


@dataclass
class Round:
    opening: int | None = None
    upper: int | None = None
    spent: int = 0

    def observe(self, low, high):
        # Every quote and receipt constrains the same opening wallet. Pairwise
        # overlap alone cannot explain a drift across several abbreviated displays.
        lower, upper = low + self.spent, high + self.spent
        if self.opening is not None:
            lower, upper = max(lower, self.opening), min(upper, self.upper)
        if lower > upper:
            raise Takeover("InconsistentRoundBalance")
        self.opening, self.upper = lower, upper

    def permits(self, policy, balance, cost, high=None):
        self.observe(balance, balance if high is None else high)
        return (
            0 < cost <= balance
            and policy.permits_mana(balance, cost)
            and policy.permits_mana(self.opening, cost, self.spent)
        )

    def paid(self, cost, **readings):
        self.spent += cost
        self.observe(readings["after"], readings.get("upper", readings["after"]))
        return dict(opening=self.opening, opening_max=self.upper, spent=self.spent, cost=cost, **readings)


def _one(view, signal):
    boxes = view.boxes(signal)
    return boxes[0] if len(boxes) == 1 else None


def _number(text):
    return int(text.replace(",", ""))


def _center(box):
    return box[0] + box[2] // 2, box[1] + box[3] // 2


def _inset(view, signal, left, right):
    box = _one(view, signal)
    return box and left <= box[0] - view.width // 2 < box[0] + box[2] - view.width // 2 <= right


def _stock(view):
    book = _one(view, "book")
    if not book:
        return None
    # A final title can still be visible after its counter has entered the footer.
    _, top, _, height = view.spec.reads["books"].roi
    _, dy, _, h = view.spec.reads["stock"].roi
    if book[1] + dy + h // 2 >= top + height:
        return None
    if stock := view.match("stock", book):
        return _number(stock[1])


def _book_rows(view):
    rows = [(m[1], _center(box)[1]) for m, box in view.items("books")]
    return dict(rows) if len(rows) >= 2 and len(dict(rows)) == len(rows) else {}


def _price(view, single):
    x, y = _center(single)
    coins = [
        b for b in view.boxes("draw_mana") if abs(_center(b)[0] - x) < 92 and 18 < _center(b)[1] - y < 72
    ]
    if len(coins) == 1 and (price := view.match("draw_cost", coins[0])):
        return _number(price[0])


def _unselected(view):
    if view.has("selected") or view.boxes("ten"):
        return False
    single = _one(view, "single")
    return single is not None and _price(view, single) == 0


def _choose_book(panel, view):
    """Scroll only the idle list. A cut-off title alone never authorizes selection."""
    layout = panel.catalog["book_list"]
    rows = None
    for page in range(layout["pages"]):
        books = view.boxes("book")
        if not _unselected(view) or len(books) > 1:
            return None
        stock = _stock(view)
        if stock is not None:
            if not stock:
                return None
            panel.act(
                "select_book",
                lambda v: _unselected(v) and v.boxes("book") == books and _stock(v) == stock,
            )
            chosen = panel.view("circle")
            return chosen if chosen.has("selected") and _stock(chosen) == stock else None
        if rows is None:
            rows = _book_rows(view)
        if not rows or page + 1 == layout["pages"] or not (tail := view.box("book_tail")):
            return None
        # Keep the endpoint inside the scrollable area, even with a high last row.
        long_swipe = not books and _center(tail)[1] >= layout["long_from"]
        panel.act(
            "scroll_books" if long_swipe else "reveal_book",
            lambda v: (
                _unselected(v)
                and v.box("book_tail") == tail
                and v.boxes("book") == books
                and _book_rows(v) == rows
            ),
        )
        view = panel.view("circle")
        following = _book_rows(view)
        shifts = [rows[k] - following[k] for k in rows.keys() & following.keys()]
        if not shifts or min(shifts) < layout["min_shift"] or max(shifts) - min(shifts) > layout["jitter"]:
            return None
        rows = following


def _balance(view):
    amount = view.match("draw_wallet")
    if not amount:
        return None
    value = _number(amount[1])
    if amount[2]:
        # Without proof of rounding direction allow one displayed unit either way.
        return max(0, value - 1) * 1_000_000, (value + 1) * 1_000_000 - 1
    return value, value


@dataclass(frozen=True)
class Draw:
    stock: int
    occupied: int
    capacity: int
    cost: int
    low: int
    high: int


def _draw_quote(view: View):
    single, ten = _one(view, "single"), _one(view, "ten")
    empty, large = _one(view, "empty"), _one(view, "hundred")
    stock, slots, wallet = _stock(view), view.match("slots"), _balance(view)
    if not (single and ten and empty and large and stock and slots and wallet and _one(view, "selected")):
        return None
    x, y = _center(single)
    right, baseline = _center(ten)
    if (
        not 135 < right - x < 365
        or abs(baseline - y) > 18
        or abs(_center(empty)[1] - _center(large)[1]) > 21
        or not 0 < _center(large)[0] - _center(empty)[0] < 200
    ):
        return None
    price = _price(view, single)
    if price is not None and price > 0 and int(slots[1]) < int(slots[2]):
        return Draw(stock, int(slots[1]), int(slots[2]), price, *wallet)


def _draw(ctx, budget):
    panel = ctx.panel
    view = panel.view("circle")
    if not view.has("selected"):
        view = _choose_book(panel, view)
        if not view:
            return None
    quote = _draw_quote(view)
    if not quote or not budget.permits(ctx.policy, quote.low, quote.cost, quote.high):
        return None
    ctx.begin("summon")
    panel.act("draw", lambda v: _draw_quote(v) == quote)
    panel.act("accept_draw")
    after = panel.view("circle")
    stock, wallet = _stock(after), _balance(after)
    if (
        stock != quote.stock - 1
        or not wallet
        or not quote.low - quote.cost <= wallet[1]
        or not wallet[0] <= quote.high - quote.cost
        or wallet[0] > quote.low
    ):
        raise Takeover("UnverifiedDraw")
    return budget.paid(quote.cost, stock=stock, before=quote.low, after=wallet[0], upper=wallet[1])


def _candidate(view):
    levels = [box for _, box in view.items("levels")]
    for star in sorted(view.boxes("stars"), key=lambda b: (b[1] // 14, b[0])):
        x, y, width, _ = star
        if not any(-17 <= box[0] - x <= width / 2 and 28 <= box[1] - y < 75 for box in levels):
            return star


def _name(view, field):
    if field == "item_name":
        labels = view.items(field)
        return labels[0][0][1] if len(labels) == 1 else None
    if result := view.match(field):
        return result[1]


def _rune_quote(view, item):
    coin = _one(view, "rune_mana")
    fee = coin and view.match("rune_cost", coin)
    wallet, level = view.match("rune_wallet"), view.match("level")
    if (
        fee
        and wallet
        and level
        and int(level[1]) == 1
        and _name(view, "quote_name") == item
        and _inset(view, "pay", -292, -23)
        and -219 < _center(coin)[0] - view.width // 2 < -65
    ):
        return _number(wallet[0]), _number(fee[0])


def _upgrade(ctx, budget, item):
    panel = ctx.panel
    quote = _rune_quote(panel.view("quote"), item)
    if not quote or not budget.permits(ctx.policy, *quote):
        return None
    before, cost = quote
    ctx.begin("enhance")
    panel.act("pay", lambda v: _rune_quote(v, item) == quote)

    def result(view):
        return _name(view, "result_name") == item and _inset(view, "accept", 18, 318)

    if not result(panel.view("enhanced")):
        raise Takeover("WrongRune")
    panel.act("accept_rune", result)
    paid = panel.view("quote")
    wallet, level = paid.match("rune_wallet"), paid.match("level")
    if (
        not wallet
        or _number(wallet[0]) != before - cost
        or not level
        or int(level[1]) != 2
        or _name(paid, "after_name") != item
    ):
        raise Takeover("UnverifiedRune")
    return budget.paid(cost, before=before, after=before - cost)


def _rune(ctx, budget):
    panel = ctx.panel
    panel.act("manage")
    star = _candidate(panel.view("bag"))
    if not star:
        return None
    x, y, w, h = star
    panel.act("pick", lambda v: _candidate(v) == star, restrict=(x - 3, y - 3, w + 6, h + 6))
    item = _name(panel.view("item"), "item_name")
    if not item:
        panel.act("close_item")
        return None
    panel.act("inspect", lambda v: _name(v, "item_name") == item and bool(_one(v, "power")))
    evidence = _upgrade(ctx, budget, item)
    panel.act("close_quote")
    return evidence


def perform(ctx: Visit, key: str, row: MissionRow, budget: Round):
    """Return to the island. Successful evidence stays pending until mission progress is confirmed."""
    panel = ctx.panel
    initial = panel.view("detail")
    dx, top, width, height = panel.catalog["launch"]
    left = initial.width // 2 + dx

    def permitted(view):
        detail = view.match(key)
        # The dimmed list behind the dialog can contain the same button label.
        count = sum(
            left <= x < x + w <= left + width and top <= y < y + h <= top + height
            for x, y, w, h in view.boxes("launch")
        )
        return detail and view.width == initial.width and int(detail[1]) == row.current and count == 1

    if not permitted(initial):
        panel.act("cancel")
        panel.act("close")
        return None
    scene = panel.act(key, permitted, restrict=(left, top, width, height))
    if key == "summon":
        evidence = _draw(ctx, budget)
        panel.act("close_circle")
    else:
        if scene == "monsters":
            panel.act("tab")
        evidence = _rune(ctx, budget)
        panel.act("close_bag")
        panel.act("close_monsters")
    return evidence
