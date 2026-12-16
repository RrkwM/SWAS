"""Single-frame tower checks. All labels, text parsing and image matching live in the resource pack."""

from dataclasses import dataclass
from itertools import combinations

from sw_core.contracts import Takeover
from sw_core.guild_map import center, centered, unique


def _read(view, key, box=None):
    if not view.spec.reads[key].calibrated:
        raise Takeover("UncalibratedTowerField")
    match = view.match(key, box)
    if not match:
        raise Takeover("UnreadableTowerField")
    return match


def entry(view):
    x, y = center(unique(view, "entry"))
    return 80 < x < view.width - 110 and 604 < y < 699 and not view.has("title") and not view.has("peer")


def trial(view):
    centered(view, "title")
    centered(view, "peer")
    centered(view, "card")
    return True


def mode(view, *, menu=False):
    if view.has("forbidden"):
        raise Takeover("ForbiddenTower")
    active = [key for key in ("normal", "hard") if view.has(key)]
    if len(active) != 1:
        raise Takeover("UnknownTowerMode")
    centered(view, active[0])
    for key in ("menu_normal", "menu_hard", "menu_hell"):
        if menu:
            centered(view, key)
        elif view.has(key):
            raise Takeover("UnexpectedTowerMenu")
    return active[0]


def leave(view):
    mode(view)
    centered(view, "board_x")
    return True


def select(panel, difficulty):
    if difficulty not in ("normal", "hard"):
        raise Takeover("ForbiddenTower")
    old = mode(panel.view("board"))
    if old != difficulty:
        panel.act("openMenu", lambda v: mode(v) == old)
        panel.act(
            "chooseNormal" if difficulty == "normal" else "chooseHard", lambda v: mode(v, menu=True) == old
        )
    return board(panel.view(difficulty), difficulty)


@dataclass(frozen=True)
class Board:
    difficulty: str
    floor: int
    energy: tuple[int, int]


def board(view, difficulty):
    if mode(view) != difficulty:
        raise Takeover("ChangedTowerMode")
    focus = unique(view, "focus")
    a, b = center(focus)
    left, top, right, bottom = view.spec.catalog["focus_bounds"]
    if not (left <= a - view.width // 2 <= right and top < b < bottom):
        raise Takeover("UnverifiedTowerLevel")
    floor = int(_read(view, "floor", focus)[0])
    return Board(difficulty, floor, meter(view))


def meter(view):
    energy = tuple(map(int, _read(view, "energy").groups()))
    if not energy[1] or energy != tuple(map(int, _read(view, "energy_check").groups())):
        raise Takeover("InvalidTowerEnergy")
    return energy


def cleared(view):
    # Only explicit completion stamps count. Locked or ready slots never grant progress.
    levels = []
    for box in view.boxes("stamp"):
        levels.append(int(_read(view, "prior", box)[0]))
    if len(set(levels)) != len(levels):
        raise Takeover("DuplicateTowerStamp")
    return levels


@dataclass(frozen=True)
class Quote:
    floor: int
    price: int
    last: int

    @property
    def size(self):
        return self.last - self.floor + 1

    @property
    def cost(self):
        return self.price * self.size


def quote(view, first, series, catalog):
    if view.has("forbidden"):
        raise Takeover("ForbiddenTower")
    if int(_read(view, "prepared")[1]) != first:
        raise Takeover("ChangedTowerFloor")
    bolt = unique(view, "bolt")
    x, y = center(bolt)
    start_x, start_y = center(unique(view, "start"))
    price = int(_read(view, "cost", bolt)[0])
    edge, row, dx, dy = catalog["price_anchor"]
    span, low, high = catalog["start_offset"]
    if (
        int(_read(view, "cost_check", bolt)[0]) != price
        or not price
        or abs(view.width - x - edge) > dx
        or abs(y - row) > dy
        or abs(start_x - x) > span
        or not low <= start_y - y <= high
    ):
        raise Takeover("InvalidTowerPrice")
    team = sorted(center(b) for b in view.boxes("team") if center(b)[0] < view.width // 2)
    gap_x, gap_y = catalog["team_spacing"]
    if len(team) != catalog["team_size"] or any(
        abs(x - a) < gap_x and abs(y - b) < gap_y for (x, y), (a, b) in combinations(team, 2)
    ):
        raise Takeover("IncompleteTowerTeam")
    last = first
    if series:
        a, b = center(unique(view, "series"))
        span, low, high = catalog["series_offset"]
        last = int(_read(view, "end")[1])
        if (
            abs(a - start_x) > span
            or not low < b - start_y < high
            or last - first + 1 != catalog["segment"]
            or last % catalog["segment"]
        ):
            raise Takeover("ChangedTowerSegment")
    return Quote(first, price, last)


def manual(view, first):
    return (
        not view.has("automatic")
        and not view.has("running")
        and len(view.boxes("manual")) == 1
        and int(_read(view, "stage")[1]) == first
    )


def result(view, difficulty, last):
    if view.has("forbidden"):
        raise Takeover("ForbiddenTower")
    proof = _read(view, "result")
    if int(proof[1]) != last or view.spec.catalog["modes"].get(proof[2]) != difficulty:
        raise Takeover("MismatchedTowerResult")
    return int(proof[1])


def rewards(view, bid):
    centered(view, "confirm")
    if bid.size == 1:
        return (bid.floor,)
    columns = view.spec.catalog["columns"]
    if not view.spec.reads["awards"].calibrated:
        raise Takeover("UncalibratedTowerField")
    items = view.items("awards")
    if len(items) != bid.size:
        raise Takeover("IncompleteTowerRewards")
    grid = view.spec.catalog["reward_grid"]
    origin_x, origin_y = grid["first"]
    step_x, step_y = grid["pitch"]
    dx, dy = grid["tolerance"]
    if (
        not 0 < columns <= bid.size
        or bid.size % columns
        or not 0 < 2 * dx < step_x
        or not 0 < 2 * dy < step_y
    ):
        raise Takeover("InvalidTowerGrid")
    slots = {}
    for m, box in items:
        x, y = center(box)
        u, v = x - view.width // 2 - origin_x, y - origin_y
        col, row = round(u / step_x), round(v / step_y)
        if (
            not 0 <= col < columns
            or not 0 <= row < bid.size // columns
            or abs(u - col * step_x) > dx
            or abs(v - row * step_y) > dy
            or (row, col) in slots
        ):
            raise Takeover("MisplacedTowerReward")
        slots[row, col] = int(m[1])
    floors = tuple(slots[key] for key in sorted(slots))
    if floors != tuple(range(bid.floor, bid.last + 1)):
        raise Takeover("MismatchedTowerRewards")
    return floors


def ending(view, difficulty, last):
    result(view, difficulty, last)
    centered(view, "stop")
    centered(view, "next")
    unique(view, "balance")
    return tuple(map(int, _read(view, "settled").groups()))
