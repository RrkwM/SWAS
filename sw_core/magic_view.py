"""Evidence for one right-docked timed shop, using only native Maa observations."""

from dataclasses import dataclass

from sw_core.contracts import Takeover
from sw_core.cycles import mana_bounds, mana_debit


def center(box):
    x, y, w, h = box
    return x + w // 2, y + h // 2


def offset(box, base):
    x, y = center(box)
    u, v = center(base)
    return x - u, y - v


def close_to(a, b, distance):
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) <= distance


def one(view, key):
    boxes = view.boxes(key)
    return boxes[0] if len(boxes) == 1 else None


def button(view, key):
    box = one(view, key)
    dx, top, width, height = view.spec.catalog["buttons"][key]
    left = view.width + dx
    if box:
        x, y, w, h = box
        if left <= x < x + w <= left + width and top <= y < y + h <= top + height:
            return box


def _roof(view, mode, matches):
    gate = view.box("gate")
    if gate and matches:
        # Adjacent animation samples may recognize the very same roof. All pairs
        # must agree, including the box Maa will actually click.
        tolerance = view.spec.catalog["aliases"]
        if any(not close_to(center(a), center(b), tolerance) for a in matches for b in matches):
            return None
        box = matches[0] if len(matches) == 1 else view.box(mode + "_building")
        if box not in matches:
            return None
        radius = view.spec.catalog["radius"]
        if all(abs(d) <= limit for d, limit in zip(offset(box, gate), radius, strict=True)):
            return box


def _glowing(view, mode, box):
    # Three rotating glyphs leave broad, connected arcs on both sides of the building.
    width, height, span, radius = view.spec.catalog["aura"][mode]
    x, y = center(box)
    arcs = [
        (u, u + w)
        for u, v, w, h in view.boxes("glow")
        if w >= width and h >= height and abs(v + h // 2 - y) < radius and abs(u + w // 2 - x) < radius
    ]
    return len(arcs) >= 2 and min(a for a, _ in arcs) <= x - span and max(b for _, b in arcs) >= x + span


def building(view, mode):
    """The portal and target roof must be unique. A player may have only one shop."""
    return _roof(view, mode, view.boxes(mode + "_building"))


def pair(view, mode):
    other = next(k for k in view.spec.catalog["shops"] if k != mode)
    box = building(view, mode)
    if not box:
        return None
    matches = view.boxes(other + "_building")
    if not matches:
        return box, other, None
    peer = _roof(view, other, matches)
    if peer and not close_to(center(box), center(peer), max(box[2], peer[2])):
        return box, other, peer


def selected(view, mode, *, just_picked=False):
    """A faint rotating highlight alone cannot identify a shop. Never adopt an old selection."""
    if not button(view, "menu") or not (boxes := pair(view, mode)):
        return False
    box, other, peer = boxes
    if peer and _glowing(view, other, peer):
        return False
    return just_picked or _glowing(view, mode, box)


def _field(view, key, anchor=None):
    return view.match(key, anchor) if view.spec.reads[key].calibrated else None


def _pair(view, first, second, anchor=None):
    a, b = _field(view, first, anchor), _field(view, second, anchor)
    if a and b and a.groups() == b.groups():
        return a.groups()


def _number(text):
    return int(text.replace(",", ""))


@dataclass(frozen=True)
class Wallet:
    low: int
    high: int
    other: int

    @classmethod
    def parse(cls, digits, abbreviated, reserve):
        value = _number(digits)
        other = _number(reserve)
        return cls(*mana_bounds(value, abbreviated), other)

    def explains(self, after, cost):
        return after.other == self.other and mana_debit((self.low, self.high), (after.low, after.high), cost)


@dataclass(frozen=True)
class Shelf:
    mode: str
    width: int
    places: tuple
    wallet: Wallet


def _spaced(values, pitch):
    return len(values) >= 2 and all(pitch[0] <= b - a <= pitch[1] for a, b in zip(values, values[1:]))


def grid(view):
    """Bind products to actual pedestals. A clipped or incomplete row is not inventory."""
    catalog = view.spec.catalog
    stands = sorted(view.boxes("stand"), key=lambda b: (b[1], b[0]))
    rows = {}
    for stand in stands:
        x, y = center(stand)
        rows.setdefault(y, []).append(x)
    if not _spaced(list(rows), catalog["row_pitch"]):
        raise Takeover("IncompleteShelf")
    columns = next(iter(rows.values()))
    if not _spaced(columns, catalog["column_pitch"]) or any(xs != columns for xs in rows.values()):
        raise Takeover("IncompleteShelf")
    return tuple(stands)


def countdown(view):
    # A clipped separator in either crop invalidates that read. A clear disagreement
    # is never decided by a majority, and an isolated number never drives a window.
    times = []
    regions = set()
    for key in view.spec.catalog["clock_reads"]:
        region = tuple(view.spec.reads[key].roi)
        if region in regions:
            continue
        regions.add(region)
        value = _field(view, key)
        if value:
            times.append(value.groups())
            if len(times) == 2:
                return times[0] if times[0] == times[1] else None


def funds(view):
    money = _pair(view, "wallet", "wallet_check")
    reserve = _field(view, "reserve")
    if money and reserve:
        return Wallet.parse(*money, reserve[1])


def read(view, mode):
    if not (
        button(view, "close")
        and one(view, "wallet")
        and one(view, "hourglass")
        and one(view, mode + "_funds")
        and view.has(mode + "_title")
    ):
        raise Takeover("WrongShop")
    time = countdown(view)
    wallet = funds(view)
    if not time or not wallet:
        raise Takeover("IncompleteShopReading")
    hours, minutes, seconds = map(int, time)
    remaining = (hours * 60 + minutes) * 60 + seconds
    return Shelf(mode, view.width, grid(view), wallet), remaining


def idle(view):
    return not any(view.has(key) for key in ("cancel", "buy", "mark", "ack", "approve", "decline"))


def stock(view, places, key):
    tolerance, top, bottom = view.spec.catalog["tile_offset"]
    positions = {}
    for icon in view.boxes(key):
        candidates = []
        for i, place in enumerate(places):
            dx, dy = offset(icon, place)
            if abs(dx) <= tolerance and top < dy < bottom:
                candidates.append(i)
        if len(candidates) != 1 or candidates[0] in positions:
            raise Takeover("UnboundProduct")
        positions[candidates[0]] = icon
    return positions


def marked(view, place):
    catalog = view.spec.catalog
    mark = one(view, "mark")
    return bool(
        mark and close_to(offset(mark, place), catalog["selection_offset"], catalog["selection_tolerance"])
    )


def dialog(view, place):
    """A tick on the correct tile and a single control pair prove quote ownership."""
    buy, cancel = one(view, "buy"), one(view, "cancel")
    if buy and cancel and marked(view, place):
        geometry = view.spec.catalog
        lo, hi = geometry["quote_band"]
        if lo < center(buy)[1] < hi and close_to(
            offset(cancel, buy), geometry["cancel_offset"], geometry["cancel_tolerance"]
        ):
            # The entire quote is left of the dock. This also rejects superimposed dialogs.
            if cancel[0] + cancel[2] < view.width - geometry["dock_width"]:
                return buy, cancel


@dataclass(frozen=True)
class Quote:
    item: str
    slot: int
    quantity: int
    held: int
    cost: int
    buy: tuple
    cancel: tuple
    coin: tuple
    members: tuple = ()


def quote(view, shelf, item, slot):
    catalog = view.spec.catalog
    spec = catalog["items"][item]
    keys = dialog(view, shelf.places[slot])
    coin = one(view, "mana")
    if not keys or not coin or shelf.mode not in spec["shops"]:
        return None
    if not (icon := stock(view, shelf.places, item).get(slot)):
        return None
    buy, cancel = keys
    layout = spec["layout"]
    if not close_to((coin[0] - buy[0], coin[1] - buy[1]), catalog["coin_offset"][layout], 5):
        return None
    title = _field(view, item, buy)
    price = _pair(view, layout + "_cost", layout + "_check", coin)
    held = _pair(view, layout + "_owned", layout + "_count", buy)
    if not title or not price or not held or _number(price[0]) <= 0:
        return None
    quantity = int(title[1]) if title.groups() and title[1] else 1
    if key := spec.get("pack_field"):
        # The shelf count varies at each refresh. Bind the tile to this offer on the input frame.
        pack = _field(view, key, icon)
        if not pack or int(pack[1]) != quantity:
            return None
    elif quantity != spec.get("quantity"):
        return None
    if "detail" in spec and not _field(view, spec["detail"], buy):
        return None
    members = ()
    if "members" in spec:
        count = _field(view, spec["members"], buy)
        if not count or int(count[1]) >= int(count[2]):
            return None
        members = tuple(map(int, count.groups()))
    return Quote(item, slot, quantity, _number(held[0]), _number(price[0]), buy, cancel, coin, members)


def payment(view, shelf, offer):
    """The native modal darkens the selected tile and hides the product name."""
    catalog = view.spec.catalog
    yes, no, mark = (one(view, key) for key in ("approve", "decline", "dim_mark"))
    place = shelf.places[offer.slot]
    if not (
        yes
        and no
        and mark
        and close_to(offset(no, yes), catalog["dialog_offset"], catalog["dialog_limit"])
        and abs(center(yes)[0] + center(no)[0] - view.width) <= catalog["dialog_limit"]
        and close_to(offset(mark, place), catalog["selection_offset"], catalog["selection_tolerance"])
        and funds(view) == shelf.wallet
    ):
        return None
    price = _pair(view, "price_prompt", "price_check")
    time = countdown(view)
    if time and price and _number(price[0]) == offer.cost:
        h, m, s = map(int, time)
        return (h * 60 + m) * 60 + s


def stamp(view, place):
    spec = view.spec.catalog
    matches = [
        box
        for box in view.boxes("stamped")
        if close_to(offset(box, place), spec["stamp_offset"], spec["stamp_tolerance"])
    ]
    if len(matches) == 1:
        return matches[0]


def delivery(view, shelf, offer):
    """A sold slot can be reopened, but has only a receipt acknowledgment."""
    layout = view.spec.catalog["items"][offer.item].get("receipt")
    place = shelf.places[offer.slot]
    ack = one(view, "ack")
    if not (
        layout
        and ack
        and stamp(view, place)
        and marked(view, place)
        and not any(view.has(k) for k in ("buy", "cancel", "approve", "decline"))
    ):
        return None
    title = _field(view, layout + "_title", ack)
    units = _pair(view, layout + "_received", layout + "_total", ack)
    if (
        title
        and int(title[1]) == offer.quantity
        and units
        and _number(units[0]) == offer.held + offer.quantity
    ):
        return _number(units[0])
