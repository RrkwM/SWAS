"""Read one visible shelf at a time. Never infer an offer from its column number."""

from dataclasses import dataclass

from sw_core.contracts import Takeover
from sw_core.exchange_plan import center, number, one


@dataclass(frozen=True)
class Offer:
    item: str
    currency: str
    corner: tuple[int, ...]
    icon: tuple[int, ...] | None
    pack: int
    cost: int
    used: int
    quota: int
    balance: int

    @property
    def left(self):
        return self.quota - self.used

    def values(self):
        return dict(
            pack=self.pack,
            cost=self.cost,
            used=self.used,
            quota=self.quota,
            left=self.left,
            balance=self.balance,
        )


def _bounds(view):
    start, end = one(view, "selected"), one(view, "exit")
    if not start or not end:
        raise Takeover("AmbiguousShelf")
    geometry = view.spec.catalog["geometry"]
    left = start[0] + geometry["shelfInset"]
    right = end[0] + end[2] + geometry["shelfEnd"]
    if not 0 <= left < left + geometry["window"] <= right <= view.width:
        raise Takeover("AmbiguousShelf")
    return left, right


def _active(view):
    tabs = [k for k in view.spec.catalog["tabs"] for _ in view.boxes("on" + k)]
    if len(tabs) > 1 or (tabs and tabs[0] in view.spec.catalog["currencies"] and view.has("tab" + tabs[0])):
        raise Takeover("AmbiguousCounter")
    return tabs[0] if tabs else None


def _balance(view, currency):
    wallets = [(k, b) for k in view.spec.catalog["tabs"] for b in view.boxes("wallet" + k)]
    if len(wallets) != 1 or wallets[0][0] != currency:
        return None
    box = wallets[0][1]
    dx, y = view.spec.catalog["geometry"]["wallet"][currency]
    u, v = center(box)
    if abs(u - view.width // 2 - dx) > 5 or abs(v - y) > 5:
        return None
    amount = view.match("balance", box)
    if amount:
        value = number(amount[0])
        confirm = view.match("balanceShort" if value < 10 else "balanceWide", box)
        if confirm and number(confirm[0]) == value:
            return value


def _inside(view, signal, corner):
    dx, dy, w, h = view.spec.catalog["geometry"]["price"]
    left, top = corner[0] + dx, corner[1] + dy
    return [
        b for b in view.boxes(signal) if left <= center(b)[0] < left + w and top <= center(b)[1] < top + h
    ]


def _price(view, corner, currency):
    coins = [(k, b) for k in view.spec.catalog["currencies"] for b in _inside(view, "coin" + k, corner)]
    if len(coins) != 1 or coins[0][0] != currency:
        return None
    icon = coins[0][1]
    left, right, row = view.spec.catalog["geometry"]["coin"]
    if not left <= icon[0] - corner[0] <= right or abs(center(icon)[1] - corner[1] - row) > 4:
        return None
    if amount := view.match("price", icon):
        return number(amount[0])


def _cards(view):
    start, end = _bounds(view)
    width = view.spec.catalog["geometry"]["width"]
    return [b for b in view.boxes("card") if start <= b[0] and b[0] + width <= end]


def _locate(view, icon):
    dx, dy = view.spec.catalog["geometry"]["offset"]
    icons = view.boxes(icon)
    if len(icons) > 1:
        raise Takeover("AmbiguousOffer")
    if icons:
        x, y, _, _ = icons[0]
        matches = [b for b in _cards(view) if abs(x - b[0] - dx) <= 3 and abs(y - b[1] - dy) <= 3]
        if len(matches) == 1:
            return matches[0], icons[0]


def offer(view, item, *, previous=None):
    catalog = view.spec.catalog
    spec = catalog["items"][item]
    currency, key = spec["currency"], spec["icon"]
    if spec["calibrated"] is not True or currency not in catalog["currencies"] or _active(view) != currency:
        return None
    found = _locate(view, key)
    if found:
        corner, icon = found
    else:
        # A sold-out card dims its illustration. The title, location, pack,
        # exhausted ratio and purchased stamp must agree independently.
        matches = [
            b
            for b in _cards(view)
            if _inside(view, "sold", b)
            and (title := view.match("title", b))
            and title[0] == catalog["titles"][key]
        ]
        if len(matches) != 1 or (previous and (previous.item != item or previous.corner != matches[0])):
            return None
        corner, icon = matches[0], None
    title, quota, pack = (view.match(k, corner) for k in ("title", "quota", "pack"))
    if not (title and quota and pack) or (
        title[0] != catalog["titles"][key] or quota[1] != catalog["period"][spec["period"]]
    ):
        return None
    used, limit = int(quota[2]), int(quota[3])
    balance = _balance(view, currency)
    sold = _inside(view, "sold", corner)
    if balance is None or used > limit or _inside(view, "prism", corner):
        return None
    if used == limit:
        if len(sold) != 1 or any(_inside(view, "coin" + k, corner) for k in catalog["currencies"]):
            return None
        price = 0
    elif sold or not icon or not (price := _price(view, corner, currency)):
        return None
    return Offer(item, currency, corner, icon, int(pack[1]), price, used, limit, balance)


def _pivot(view, key):
    controls = view.boxes("on" + key) + view.boxes("tab" + key)
    if len(controls) == 1 and view.box("pivot") == controls[0]:
        return controls[0]


def _tab(view, currency):
    cfg = view.spec.catalog["geometry"]
    tabs = view.spec.catalog["tabs"]
    pivot = _pivot(view, cfg["tabPivot"])
    target = one(view, "tab" + currency)
    if not pivot or not target:
        return None
    x, y = center(pivot)
    u, v = center(target)
    dx = (tabs.index(currency) - tabs.index(cfg["tabPivot"])) * cfg["tabStride"]
    left, right = _bounds(view)
    if left < u < right and abs(u - x - dx) <= 5 and abs(v - y) <= 5:
        return target


def counter(panel, currency):
    view = panel.view("shelf")
    if currency not in panel.catalog["currencies"]:
        return None
    tabs = panel.catalog["tabs"]
    cfg = panel.catalog["geometry"]
    for _ in range(len(tabs)):
        if _active(view) == currency:
            return view
        key = "tab" + currency
        if view.has(key):
            tab = _tab(view, currency)
            if not tab:
                return None
            panel.act("open" + currency, lambda v: _tab(v, currency) == tab and _active(v) != currency)
            switched = panel.view("shelf")
            return switched if _active(switched) == currency else None
        # The pivot tab remains visible at both ends of the horizontal strip.
        anchor = cfg["tabPivot"]
        pivot = _pivot(view, anchor)
        if not pivot:
            return None
        direction = 1 if tabs.index(currency) < tabs.index(anchor) else -1
        x = center(pivot)[0] + direction * cfg["tabShift"]
        start, end = _bounds(view)
        if not start < x < end:
            return None
        panel.act(
            "earlier" if direction > 0 else "later",
            lambda v: not v.has(key) and _active(v) != currency and _pivot(v, anchor) == pivot,
        )
        view = panel.view("shelf")
        after = _pivot(view, anchor)
        if not after or (after[0] - pivot[0]) * direction < cfg["minShift"]:
            return None


def _headings(view):
    left, right = _bounds(view)
    cfg = view.spec.catalog["geometry"]
    labels = []
    # Overlapping OCR windows also retain partially visible edge titles as movement evidence.
    last = right - cfg["window"]
    windows = [*range(left, last - cfg["jitter"], cfg["step"]), last]
    for x in windows:
        for m, box in view.items("headings", (x, 0, 1, 1)):
            labels.append((m[0], box[0]))
    return tuple(sorted(set(labels)))


def _shifted(before, after, direction, cfg):
    # Prefixes may be clipped at the right edge. They prove overlap only,
    # never the identity or availability of a card to be purchased.
    shifts = [
        (x - y) * direction
        for a, x in before
        for b, y in after
        if (a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a))))
    ]
    return (
        bool(shifts)
        and min(shifts) >= cfg["minShift"]
        and max(shifts) <= cfg["maxShift"]
        and (max(shifts) - min(shifts) <= cfg["jitter"])
    )


def _stationary(before, after, cfg):
    """Only compare navigation labels. Identity, quote and payment evidence remain exact."""
    return (
        bool(before)
        and len(before) == len(after)
        and all(
            a == b and abs(x - y) <= cfg["jitter"] and abs(x - y) < cfg["minShift"]
            for (a, x), (b, y) in zip(before, after, strict=True)
        )
    )


def _turn(panel, view, direction, currency):
    cfg = panel.catalog["geometry"]
    left, right = _bounds(view)
    offset, distance = cfg["drag"]
    origins = [
        b
        for b in view.boxes("drag")
        if left < center(b)[0] + offset < right
        and left < center(b)[0] + offset - direction * distance < right
    ]
    if not origins:
        return None
    origin = max(origins) if direction > 0 else min(origins)
    labels = _headings(view)
    if not labels:
        return None
    panel.act(
        "forward" if direction > 0 else "backward",
        lambda v: (
            _active(v) == currency and _stationary(labels, _headings(v), cfg) and origin in v.boxes("drag")
        ),
        restrict=origin,
    )
    moved = panel.view("shelf")
    if _active(moved) != currency:
        raise Takeover("ChangedCounter")
    following = _headings(moved)
    if _shifted(labels, following, direction, cfg):
        return moved, direction
    # Interior cards can line up with the opening gutter. Require a stationary
    # reverse swipe with the same cards and headings before changing direction.
    if direction < 0 and _stationary(labels, following, cfg):
        cards = _cards(view)
        if cards and cards == _cards(moved) and abs(min(cards)[0] - left - cfg["openingGap"]) <= 3:
            return moved, 1


def find(panel, view, item):
    spec = panel.catalog["items"][item]
    # The preceding priority may have scrolled this same counter. Return toward
    # its opening cards once, then walk forward on overlapping evidence.
    currency = spec["currency"]
    direction = -1
    geometry = panel.catalog["geometry"]
    for turn in range(geometry["pages"]):
        if current := offer(view, item):
            return current
        if turn + 1 == geometry["pages"] or _locate(view, spec["icon"]):
            return None
        step = _turn(panel, view, direction, currency)
        if not step:
            return None
        view, direction = step
