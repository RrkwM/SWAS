"""Limited rivals only. A victory needs both the same rival's countdown and a wing debit."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core.contracts import Takeover, verify_energy
from sw_core.foreground import Visit
from sw_core.vision import verify_shared_cross


@dataclass(frozen=True)
class Options:
    targets: str = ""
    wing_reserve: int = 0
    max_fights: int = 0

    def order(self):
        if (
            type(self.targets) is not str
            or type(self.max_fights) is not int
            or not 0 <= self.max_fights <= 9
            or type(self.wing_reserve) is not int
            or self.wing_reserve < 0
        ):
            raise Takeover("InvalidArenaLimits")
        if not self.targets.strip():
            return ()
        order = tuple(t.lower().strip() for t in self.targets.replace(">", ",").split(","))
        if len(set(order)) != len(order) or set(order) - {f"n{i}" for i in range(1, 10)}:
            raise Takeover("InvalidRival")
        return order


@dataclass(frozen=True)
class Rival:
    button: tuple | None = None
    prize: int = 0
    seconds: int = 0


def _cx(box):
    return box[0] + box[2] // 2


def _cy(box):
    return box[1] + box[3] // 2


def _single(items):
    if len(items) != 1:
        raise Takeover("AmbiguousChallenge")
    return items[0]


def _near(box):
    x, y, w, h = box
    return x - 7, y - 6, w + 14, h + 12


def _names(view):
    if view.kind == "gate":
        rows = [(m[0], box) for m, box in view.items("destinations")]
    else:
        rows = [(m["name"], b) for m, b in view.items(view.kind + "_lines") if m["name"]]
    return sorted(rows, key=lambda r: _cy(r[1]))


def _list_cross(view):
    cross = _single(view.boxes("close"))
    verify_shared_cross(cross, view.boxes("news_close"), "UnexpectedRivalOverlay")
    x = _cx(cross) - view.width // 2
    catalog = view.spec.catalog
    return abs(x - catalog["close_dx"][view.kind]) < catalog["close_tolerance"]


def _pages(panel, kind):
    """Overlapping scrolls. Search both sides of the initial viewport, stopping at a fixed point."""
    directions = ("gateDown", "gateUp") if kind == "gate" else (kind + "Next", kind + "Prev")
    view = panel.view(kind)
    for command in directions:
        seen = set()
        for _ in range(panel.catalog["max_pages"]):
            names = _names(view)
            signature = tuple(name for name, _ in names)
            if not names or signature in seen:
                break
            if len(set(signature)) != len(signature):
                raise Takeover("DuplicateChallenge")
            seen.add(signature)
            yield view
            anchors = [b for _, b in names if 258 <= _cy(b) <= 487]
            if not anchors:
                break
            anchor = min(anchors, key=lambda b: abs(_cy(b) - 360))
            panel.act(
                command,
                lambda live: (kind == "gate" or _list_cross(live)) and _names(live) == names,
                restrict=_near(anchor),
            )
            view = panel.view(kind)
            if not set(signature).intersection(n for n, _ in _names(view)):
                raise Takeover("LostListOverlap")


def _travel(view, catalog):
    name = catalog["destination"]
    cards = [b for title, b in _names(view) if title == name]
    if not cards:
        return None
    b = _single(cards)
    return _single(
        [m for _, m in view.items("move") if 260 <= m[0] - b[0] <= 460 and abs(_cy(b) - _cy(m)) <= 39]
    )


def _open(panel):
    panel.go("routes")
    for view in _pages(panel, "gate"):
        button = _travel(view, panel.catalog)
        if button:
            state = panel.act("enter", lambda f: _travel(f, panel.catalog) == button, restrict=_near(button))
            if state == "landing":
                panel.act("open", lambda v: len(v.boxes("challenge")) == 1)
            return True
    panel.act("shut")
    return False


def _balance(view):
    line = view.match(view.kind + "_wings")
    if not line:
        raise Takeover("UnreadableWings")
    return int(line[1]), int(line[2])


def _rivals(view, catalog):
    if view.has("blocked") or (view.kind == "first" and not view.has("active")):
        raise Takeover("NotRivalTab")
    lines = view.items(view.kind + "_lines")
    rows = {}
    names = [(m["name"], b) for m, b in lines if m["name"]]
    for name, label in names:
        # An unlimited opponent or a neighbour must never share a priced row.
        if sum(abs(_cy(label) - _cy(b)) < 50 for _, b in names) != 1:
            raise Takeover("AmbiguousRival")
        key = catalog["rivals"].get(name)
        if not key or not 159 <= _cy(label) <= 594:
            continue
        if key in rows or not view.width // 2 - 280 <= _cx(label) <= view.width // 2 + 85:
            raise Takeover("AmbiguousRival")

        def nearby(group, gap=40):
            return [(m[group], b) for m, b in lines if m[group] and abs(_cy(b) - _cy(label)) < gap]

        attacks = nearby("attack", 25)
        cooling = nearby("preparing")
        # Level and wing quantity occupy the line above. An unclassified
        # token on the name's own baseline makes the intended opponent ambiguous.
        unknown = nearby("unknown", catalog["name_baseline"])
        fragments = nearby("clock_fragment", 49)
        if attacks and (nearby("timer", 49) or fragments or unknown):
            raise Takeover("AmbiguousRival")
        if cooling and not attacks:
            if unknown:
                if fragments and not nearby("timer", 49):
                    # An incomplete clock plus an extra token is not a receipt.
                    continue
                raise Takeover("AmbiguousRival")
            _, status = _single(cooling)
            times = nearby("timer", 49)
            if not times:
                # The hourglass can merge with the first digit. Never strip
                # a guessed glyph from the clock. Read the digits separately.
                clocks = view.items("clock", label) or view.items("clock_digits", label)
                if not clocks:
                    continue
                parsed, clock = _single(clocks)
                timer = parsed[0]
            else:
                timer, clock = _single(times)
            h, m, s = map(int, timer.split(":"))
            seconds = h * 3600 + m * 60 + s
            if not seconds or status[0] <= label[0] or abs(clock[0] - label[0]) > 165:
                raise Takeover("InvalidRivalTimer")
            rows[key] = Rival(seconds=seconds)
        elif attacks and not cooling:
            _, button = _single(attacks)
            wing = _single(
                [w for w in view.boxes("wing") if abs(w[0] - button[0]) <= 32 and 18 < button[1] - w[1] < 58]
            )
            prize = _single(
                [
                    p
                    for p in view.boxes("prize")
                    if label[0] < p[0] < button[0] and abs(_cy(p) - _cy(label)) < 40
                ]
            )
            merged = [(value, b) for value, b in nearby("merged") if b[0] < prize[0] < b[0] + b[2] < wing[0]]
            amounts = [
                (value, b)
                for value, b in nearby("amount")
                if 0 < _cx(b) - _cx(prize) < 80 and _cx(b) < wing[0]
            ]
            if merged or not amounts:
                direct = view.match("crystals", prize)
                if not direct or (merged and _single(merged)[0] != direct[1]) or amounts:
                    raise Takeover("InconsistentPrize")
                quantity = direct[1]
            else:
                quantity, _ = _single(amounts)
            if int(quantity) not in catalog["prizes"] or _cx(button) <= view.width // 2 + 235:
                raise Takeover("RivalPrizeChanged")
            rows[key] = Rival(button, int(quantity))
        elif attacks or cooling:
            raise Takeover("ConflictingRivalStatus")
    return rows


def _scan(ctx, kind, order):
    panel = ctx.panel
    found = {}
    for view in _pages(panel, kind):
        tickets, capacity = _balance(view)
        for key, rival in _rivals(view, panel.catalog).items():
            if key not in order or key in found:
                continue
            if rival.seconds:
                due = ctx.instant() + timedelta(seconds=rival.seconds)
                last = ctx.receipt(key)
                if not last or last.status != "won" or last.due <= ctx.instant().timestamp():
                    ctx.note(key, "cooling", due, wings=tickets, capacity=capacity)
                found[key] = due
            else:
                last = ctx.receipt(key)
                if last and last.due > ctx.instant().timestamp():
                    raise Takeover("PrematureRival")
                found[key] = None
        if all(k in found for k in order):
            break
    return found


def _find(panel, kind, key):
    for view in _pages(panel, kind):
        rival = _rivals(view, panel.catalog).get(key)
        if rival:
            return rival, _balance(view)
    raise Takeover("MissingRival")


def _formation(view, catalog):
    center = view.width // 2
    for signal in ("stage", "versus"):
        boxes = view.boxes(signal)
        if len(boxes) != 1 or abs(_cx(boxes[0]) - center) > 25:
            return False
    for signal, side in (("team", -1), ("enemy", 1)):
        slots = [
            ((_cx(b) - center) * side, _cy(b)) for b in view.boxes(signal) if (_cx(b) - center) * side > 0
        ]
        if len(slots) != catalog["team_size"] or any(
            sum(abs(x - sx) < 28 and abs(y - sy) < 20 for x, y in slots) != 1
            for sx, sy in catalog["formation"]
        ):
            return False
    return view.covers("blank_name")


def _team(view, catalog, key, *, direct=False):
    if view.kind != "ready" or view.has("blocked"):
        return False
    names = view.items("opponent")
    if names:
        if len(names) != 1 or catalog["rivals"].get(names[0][0][1]) != key:
            return False
    elif not direct or not _formation(view, catalog):
        return False
    positions = []
    for b in view.boxes("team"):
        if _cx(b) < view.width // 2 and all(abs(x - b[0]) >= 57 or abs(y - b[1]) >= 34 for x, y in positions):
            positions.append(b[:2])
    if len(positions) != catalog["team_size"] or len(view.boxes("fee")) != 1 or len(view.boxes("start")) != 1:
        return False
    return "named" if names else "formation"


def _fight(ctx, kind, key, reserve):
    panel = ctx.panel
    rival, balance = _find(panel, kind, key)
    wings, capacity = balance
    fee = panel.catalog["wing_cost"]
    if wings < reserve + fee:
        return False
    if not rival.button:
        raise Takeover("RivalUnavailable")
    ctx.begin(key)

    # One recovery allowance for the whole fight. The reuse prompt precedes
    # payment. A tick already seen there cannot disappear or be counted twice.
    recovered = 0

    def wings_match(account, delta):
        nonlocal recovered
        current, limit = account
        if limit != capacity:
            return False
        try:
            verify_energy(wings, capacity, delta, current)
        except Takeover:
            return False
        tick = current - (wings + delta)
        if tick < recovered:
            return False
        recovered = tick
        return True

    selected_at = None

    def valid(view):
        nonlocal selected_at
        if (
            not _list_cross(view)
            or not wings_match(_balance(view), 0)
            or _rivals(view, panel.catalog).get(key) != rival
        ):
            return False
        selected_at = ctx.instant()
        return True

    scene = panel.act(kind + "Pick", valid, restrict=_near(rival.button))
    if scene == "ready":
        # An unnamed lineup is admissible only directly from this verified
        # first pick. A pending ledger entry never recreates this proof.
        def launch(view):
            direct = (
                kind == "first"
                and selected_at is not None
                and ctx.instant() - selected_at <= timedelta(seconds=panel.catalog["selection_seconds"])
            )
            return _team(view, panel.catalog, key, direct=direct)

        identity = launch(panel.view("ready"))
        if not identity:
            raise Takeover("UnconfirmedRivalTeam")
        scene = panel.act("launch", lambda v: launch(v) == identity)
    elif scene == "reuse" and kind == "again":

        def confirm_reuse(view):
            amount = view.match("again_wings")
            return (
                amount
                and wings_match(tuple(map(int, amount.groups())), 0)
                and -225 < _cx(_single(view.boxes("yes"))) - view.width // 2 < -24
            )

        if not confirm_reuse(panel.view("reuse")):
            raise Takeover("StaleWingBalance")
        scene = panel.act("reuse", confirm_reuse)
    if scene == "manual":
        scene = panel.act("enable", lambda v: not v.has("automatic") and len(v.boxes("manual")) == 1)
    if scene == "automatic":
        scene = panel.wait("result")
    if scene != "won":
        raise Takeover("UnconfirmedArenaResult")

    def reward(view):
        paid = view.match("payout")
        return paid and int(paid[0]) == rival.prize

    if not reward(panel.view("won")):
        raise Takeover("UnconfirmedRivalReward")
    panel.act("award", reward)

    def review(view):
        amount = view.match("again_wings")
        return (not amount or wings_match(tuple(map(int, amount.groups())), -fee)) and _cx(
            _single(view.boxes("continue"))
        ) < view.width // 2 < _cx(_single(view.boxes("halt")))

    panel.act("review", review)
    after, account = _find(panel, "again", key)
    if not after.seconds or not wings_match(account, -fee):
        raise Takeover("UnconfirmedRivalDebit")
    due = ctx.instant() + timedelta(seconds=after.seconds)
    ctx.finish(
        receipts=ctx.record(
            key, "won", due, before=wings, wings=account[0], capacity=capacity, cost=fee, crystals=rival.prize
        )
    )
    return True


def _close(panel, kind):
    if kind == "again":
        panel.act("againClose", _list_cross)
        kind = panel.act("stop", lambda v: _cx(_single(v.boxes("halt"))) > v.width // 2)
    if kind == "first":
        kind = panel.act("firstClose", _list_cross)
    if kind == "landing":
        panel.act("leave")


def _next_run(now, observed, order, account, reserve, catalog):
    # A ready rival left by a positive round limit gets a short follow-up.
    # A missing row never grants a fight, but should not hide later rows.
    retry = now + timedelta(minutes=1)
    unknown = now + timedelta(minutes=catalog["unknown_minutes"])
    earliest = min(observed.get(key, unknown) or retry for key in order)
    wings, capacity = account
    required = reserve + catalog["wing_cost"]
    if wings >= required:
        return earliest
    # Above capacity, only a gift or a change to the reserve can help.
    # Periodically recheck instead of projecting an impossible recovery.
    ticks = required - wings if required <= capacity else 1
    recovery = now + timedelta(minutes=ticks * catalog["wing_minutes"])
    return max(earliest, recovery)


def visit(ctx: Visit, options: Options) -> datetime:
    order = options.order()
    if not order:
        return ctx.midnight
    panel = ctx.panel
    unknown = timedelta(minutes=panel.catalog["unknown_minutes"])
    if not _open(panel):
        return ctx.instant() + unknown
    kind = "first"
    observed = _scan(ctx, kind, order)
    fights = 0
    for key in order:
        if key not in observed or observed[key]:
            continue
        if options.max_fights and fights >= options.max_fights:
            break
        if not _fight(ctx, kind, key, options.wing_reserve):
            break
        kind = "again"
        fights += 1
        observed[key] = datetime.fromtimestamp(ctx.receipt(key).due, ctx.now.tzinfo)
    account = _balance(panel.view(kind))
    due = _next_run(ctx.instant(), observed, order, account, options.wing_reserve, panel.catalog)
    _close(panel, kind)
    return max(ctx.instant() + timedelta(seconds=1), due)
