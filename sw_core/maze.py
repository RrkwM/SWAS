"""Ordinary guild rooms. Count map lamps separately from the asynchronous legacy chest."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sw_core.contracts import Takeover
from sw_core.foreground import Visit, allocation


def _order(value, allowed):
    if type(value) is tuple and all(type(x) is str for x in value):
        keys = value
    elif type(value) is str:
        if not value.strip():
            return ()
        keys = tuple(x.strip().lower() for x in value.replace(">", ",").split(","))
    else:
        raise Takeover("InvalidMazeList")
    if len(keys) != len(set(keys)) or set(keys) - allowed:
        raise Takeover("InvalidMazeList")
    return keys


@dataclass(frozen=True)
class Options:
    daily_lamps: int = 0
    rules: str = ""
    unsafe_room: str = "stop"
    rune_order: tuple[str, ...] | str = ()
    claim_cycle: bool = False
    reserve_per_lamp: int = 0
    chest_policy: str = "manual"

    def selection(self):
        if (
            type(self.daily_lamps) is not int
            or not 0 <= self.daily_lamps <= 5
            or type(self.reserve_per_lamp) is not int
            or self.reserve_per_lamp < 0
            or type(self.claim_cycle) is not bool
            or self.unsafe_room not in ("stop", "skip")
            or self.chest_policy not in ("manual", "order")
        ):
            raise Takeover("InvalidMazePolicy")
        rules = _order(self.rules, {"speed", "delay"})
        choices = ()
        if self.chest_policy == "order":
            choices = _order(self.rune_order, {"violent", "swift", "will", "left", "middle", "right"})
        if self.daily_lamps and (not rules or (self.chest_policy == "order" and not choices)):
            raise Takeover("MissingMazeSelection")
        return rules, choices

    def reservation(self, ctx, spent):
        return allocation(ctx.ledger, ctx.task, max(0, self.daily_lamps - spent) * self.reserve_per_lamp)


def _center(box):
    x, y, w, h = box
    return x + w // 2, y + h // 2


def _single(boxes):
    if len(boxes) != 1:
        raise Takeover("AmbiguousMazeControl")
    return boxes[0]


def _bounds(box, dx=6, dy=5):
    x, y, w, h = box
    return x - dx, y - dy, w + 2 * dx, h + 2 * dy


def _same_box(first, second, margin):
    # Re-detection in the click ROI can shift each edge independently.
    x, y, w, h = first
    a, b, c, d = second
    return max(abs(x - a), abs(y - b), abs(x + w - a - c), abs(y + h - b - d)) <= margin


def _pan(panel, command, anchor):
    area = _bounds(anchor, 18, 14)

    def verified(view):
        if view.has("entry"):
            return False
        x, y, w, h = area
        labels = [
            b for b in view.boxes("map_labels") if x <= _center(b)[0] < x + w and y <= _center(b)[1] < y + h
        ]
        return len(labels) == 1 and _same_box(anchor, labels[0], 10)

    panel.act(command, verified, restrict=area)


def _enter(panel):
    panel.go("map")
    for command in ("east", "west"):
        seen = set()
        for _ in range(panel.catalog["max_pan"] + 1):
            view = panel.view("world")
            if view.has("entry"):
                scene = panel.act("locate", lambda v: len(v.boxes("entry")) == 1)
                if scene == "entering":
                    panel.act(
                        "enter", lambda v: -212 < _center(_single(v.boxes("confirm")))[0] - v.width // 2 < -22
                    )
                return True
            labels = [b for b in view.boxes("map_labels") if 200 <= _center(b)[0] <= view.width - 200]
            signature = tuple(sorted((_center(b)[0] // 14, _center(b)[1] // 14) for b in labels))
            if not labels or signature in seen or len(seen) >= panel.catalog["max_pan"]:
                break
            seen.add(signature)
            anchor = min(labels, key=lambda b: abs(view.width // 2 - _center(b)[0]))
            _pan(panel, command, anchor)
    return False


def _lamps(view, catalog):
    lit, dark = (sorted(_center(b) for b in view.boxes(key)) for key in ("lamp_on", "lamp_off"))
    row = lit + dark
    count = catalog["lamps"]
    if len(row) != count:
        raise Takeover("IncompleteLampRow")
    for index, (x, y) in enumerate(row):
        expected = view.width // 2 + catalog["spacing"] * (index - count // 2)
        if abs(x - expected) > 13 or abs(y - 83) > 13:
            raise Takeover("InconsistentLampRow")
    return len(lit)


def _tiles(view):
    clear = [_center(b) for b in view.boxes("done")]
    for tile in view.boxes("open"):
        x, y = _center(tile)
        distances = [sorted([abs(x - a), abs(y - b)]) for a, b in clear]
        if not any(larger < 41 for _, larger in distances) and any(
            smaller < 24 and 89 < larger < 140 for smaller, larger in distances
        ):
            yield tile


def _energy(view):
    reading = view.match("energy")
    if not reading:
        raise Takeover("MissingMazeEnergy")
    return int(reading[1]), int(reading[2])


@dataclass(frozen=True)
class Room:
    rule: str
    points: int
    gain: int
    goal: int


def _room(view, rules):
    if view.has("test") or view.has("protected") or not view.has("easy") or len(view.boxes("battle")) != 1:
        return None
    active = [r for r in ("speed", "delay") if view.has(r)]
    if len(active) != 1 or active[0] not in rules or not _rule(view, active[0]):
        return None
    p = view.match("points")
    if not p or not p[2] or int(p[1]) >= int(p[3]):
        return None
    return Room(active[0], *map(int, p.groups()))


def _rule(view, rule):
    return [r for r in ("speed", "delay") if view.has(r + "_info")] == [rule]


def _prepare(ctx, rules, seen, lamps, energy):
    panel = ctx.panel
    view = panel.view("board")
    if _lamps(view, panel.catalog) != lamps:
        raise Takeover("LampCountChanged")
    for tile in _tiles(view):
        if tile in seen:
            continue
        seen.add(tile)
        scene = panel.act(
            "inspect",
            lambda v: tile in _tiles(v) and _lamps(v, panel.catalog) == lamps and _energy(v) == energy,
            restrict=_bounds(tile),
        )
        if scene == "locked":
            panel.act("dismiss")
            return None
        detail = _room(panel.view("room"), rules)
        if detail is None:
            panel.act("cancel")
            return None
        panel.act("prepare", lambda v: _room(v, rules) == detail)
        return detail
    return False


def _quote(view, detail, catalog):
    if view.has("protected") or view.has("test") or not _rule(view, detail.rule):
        raise Takeover("ChangedMazeRoom")
    team = []
    for b in view.boxes("team"):
        if _center(b)[0] < view.width // 2 and all(
            abs(x - b[0]) >= 57 or abs(y - b[1]) >= 34 for x, y in team
        ):
            team.append(b[:2])
    bolt = _single(view.boxes("bolt"))
    price = view.match("cost", bolt)
    x, y = _center(_single(view.boxes("start")))
    a, b = _center(bolt)
    if not price or not (0 < y - b < 105 and abs(x - a) < 95) or len(team) != catalog["team_size"]:
        raise Takeover("InvalidMazeQuote")
    return int(price[0])


def _pick(view, choices, catalog):
    labels = sorted(((m[0], b) for m, b in view.items("sets")), key=lambda item: item[1][0])
    if len(labels) != 3 or len({name for name, _ in labels}) != 3:
        raise Takeover("AmbiguousRuneSets")
    allowed = {}
    for i, (name, box) in enumerate(labels):
        x, y = _center(box)
        if (
            abs(x - view.width // 2 - (i - 1) * 171) > 55
            or not 247 <= y <= 308
            or not 0 < box[2] <= 140
            or not 0 < box[3] <= 55
        ):
            raise Takeover("MisplacedRuneSet")
        if i:
            previous = labels[i - 1][1]
            left, _, width, _ = _bounds(previous)
            if left + width > _bounds(box)[0]:
                raise Takeover("AmbiguousRuneSets")
        allowed[("left", "middle", "right")[i]] = (name, box)
        if name in catalog["sets"]:
            allowed[catalog["sets"][name]] = (name, box)
    for key in choices:
        if key in allowed:
            return allowed[key]
    return None


def _settle(panel, scene, detail, choices):
    """Return False only on a confirmed chest screen left for the player."""
    if scene == "manual":
        scene = panel.act("enable", lambda v: not v.has("automatic") and len(v.boxes("manual")) == 1)
    if scene == "automatic":
        scene = panel.wait("result")
    if scene != "won":
        raise Takeover("UnconfirmedMazeResult")
    scene = panel.act("award")
    if scene == "chest":
        selection = _pick(panel.view("chest"), choices, panel.catalog) if choices else None
        if selection is None:
            return False
        name, box = selection

        def unchanged(view):
            current = _pick(view, choices, panel.catalog)
            return current is not None and current[0] == name and _same_box(box, current[1], 3)

        panel.act("choose", unchanged, restrict=_bounds(box))

        def verified(view):
            # The title band also clips the icon. Require a single complete title.
            titles = view.items("reward_set")
            return len(titles) == 1 and titles[0][0]["set"] == name and len(view.boxes("rune_x")) == 1

        if not verified(panel.view("rune")):
            raise Takeover("UnconfirmedRuneSet")
        scene = panel.act("keep", verified)
    if scene == "room":
        view = panel.view("room")
        progress = view.match("points")
        if (
            not progress
            or not _rule(view, detail.rule)
            or int(progress[3]) != detail.goal
            or int(progress[1]) != min(detail.goal, detail.points + detail.gain)
        ):
            raise Takeover("UnconfirmedRoomProgress")
        panel.act("cancel")
    return True


def _spend(ctx, choices, detail, lamps, energy, spent, options):
    panel = ctx.panel
    cost = _quote(panel.view("ready"), detail, panel.catalog)
    if ctx.available(energy[0]) < cost:
        if panel.act("cancelReady") == "room":
            panel.act("cancel")
        return False
    ctx.begin(detail.rule)

    def eligible(view):
        return _quote(view, detail, panel.catalog) == cost and ctx.available(energy[0]) >= cost

    scene = panel.act("launch", eligible)
    if not _settle(panel, scene, detail, choices):
        # Victory and the chest are confirmed, but the board is obscured.
        # Charge the known price once. Keep the last observed lamp count
        # and its reservation until a fresh board proves the debit.
        batch = ctx.ledger.batch
        shared_cost = cost if batch and batch.pool == "normal" else 0
        ctx.finish(
            may_credit_energy=True,
            front_spent=ctx.ledger.front_spent + shared_cost,
            receipts=ctx.record(
                "lamps", "manual_chest", left=lamps, spent=spent, previous=energy[0], cost=cost
            ),
        )
        raise Takeover("ManualMazeChest")
    board = panel.view("board")
    after = _lamps(board, panel.catalog)
    now, capacity = _energy(board)
    if after + 1 != lamps or capacity != energy[1]:
        raise Takeover("UnconfirmedMazeDebit")
    ctx.finish(
        **ctx.debit(energy, (now, capacity), cost),
        foreground=options.reservation(ctx, spent + 1),
        receipts=ctx.record(
            "lamps",
            "won",
            before=lamps,
            left=after,
            spent=spent + 1,
            cost=cost,
            energy=now,
            previous=energy[0],
            gain=detail.gain,
        ),
    )
    return True


def _cycle(view, catalog, today):
    if view.has("legacy_lock"):
        raise Takeover("UnverifiedLegacy")
    period = view.match("period")
    points = view.match("personal")
    if not period or not points:
        raise Takeover("UnverifiedLegacy")
    try:
        start = date(*map(int, period.groups()[:3]))
        end = date(*map(int, period.groups()[3:]))
    except ValueError as exc:
        raise Takeover("InvalidLegacyPeriod") from exc
    if not (
        start <= today <= end
        and (end - start).days + 1 == catalog["period"]
        and int(points[2]) == catalog["threshold"]
    ):
        raise Takeover("InvalidLegacyPeriod")
    _, label = _single(view.items("legacy"))
    x, y = _center(label)

    def same_row(name):
        return [b for b in view.boxes(name) if _center(b)[0] > x and abs(_center(b)[1] - y) < 32]

    claims, taken = same_row("claim"), same_row("taken")
    if taken and claims or len(claims) + len(taken) > 1:
        raise Takeover("AmbiguousLegacyClaim")
    return start.toordinal(), int(points[1]), bool(taken), next(iter(claims), None)


def _locked_cycle(view):
    close = view.boxes("room_x")
    return (
        len(close) == 1
        and _center(close[0])[0] > view.width - 120
        and len(view.boxes("reward_title")) == len(view.boxes("legacy_lock")) == 1
        and not any(view.has(key) for key in ("personal", "claim", "taken"))
        and not any(view.items(key) or view.match(key) for key in ("period", "personal"))
    )


def _legacy(ctx):
    panel = ctx.panel
    scene = panel.act("rewards", lambda v: len(v.boxes("prize")) == 1)
    if scene == "locked_cycle":
        panel.act("closeLocked", _locked_cycle)
        ctx.note("locked_cycle", "observed")
        return

    def read(view):
        return _cycle(view, panel.catalog, ctx.instant().date())

    quote = read(panel.view("cycle"))
    cycle, score, taken, button = quote
    previous = ctx.receipt("legacy")
    if previous:
        previous_start = previous.values.get("cycle")
        if not previous_start or (
            cycle != previous_start and cycle - previous_start < panel.catalog["period"]
        ):
            raise Takeover("OverlappingLegacyPeriod")
        if cycle == previous_start:
            if previous.status in ("collected", "claimed") and not taken:
                raise Takeover("LegacyAlreadyCollected")
            if score < previous.values["points"]:
                raise Takeover("LegacyProgressRegressed")
    if not taken and button and score >= panel.catalog["threshold"]:
        ctx.begin("legacy")
        panel.act("collect", lambda v: read(v) == quote, restrict=_bounds(button))
        if read(panel.view("awarded")) != (cycle, score, True, None):
            raise Takeover("UnconfirmedLegacy")
        ctx.finish(receipts=ctx.record("legacy", "claimed", cycle=cycle, points=score))
        panel.act("closeAwarded")
        return
    elif taken:
        ctx.note("legacy", "collected", cycle=cycle, points=score)
    else:
        ctx.note("legacy", "observed", cycle=cycle, points=score)
    panel.act("closeRewards")


def visit(ctx: Visit, options: Options) -> datetime:
    rules, choices = options.selection()
    if not options.daily_lamps and not options.claim_cycle:
        return ctx.midnight
    panel = ctx.panel
    retry = min(ctx.midnight, ctx.instant() + timedelta(minutes=panel.catalog["recheck_minutes"]))
    if not _enter(panel):
        return retry
    previous = ctx.receipt("lamps")
    spent = previous.values["spent"] if previous and previous.day == ctx.day else 0
    seen = set()
    due = ctx.midnight
    for _ in range(panel.catalog["limit"]):
        if spent >= options.daily_lamps:
            break
        board = panel.view("board")
        lamps = _lamps(board, panel.catalog)
        used_today = panel.catalog["lamps"] - lamps
        if (
            previous
            and previous.day == ctx.day
            and previous.status == "manual_chest"
            and lamps >= previous.values["left"]
        ):
            raise Takeover("UnconfirmedMazeDebit")
        if spent > used_today:
            raise Takeover("DailyLampsIncreased")
        # The UI's daily ceiling includes lamps spent outside this process.
        if spent < used_today:
            ctx.save(
                receipts=ctx.record("lamps", "observed", left=lamps, spent=used_today),
                foreground=options.reservation(ctx, used_today),
            )
        spent = used_today
        if spent >= options.daily_lamps or not lamps:
            break
        energy = _energy(board)
        detail = _prepare(ctx, rules, seen, lamps, energy)
        if detail is False:
            due = retry
            break
        if detail is None:
            if options.unsafe_room == "stop":
                panel.act("leave")
                raise Takeover("UnsafeMazeRoom")
            continue
        if not _spend(ctx, choices, detail, lamps, energy, spent, options):
            due = retry
            break
        spent += 1
        seen.clear()
    if options.claim_cycle:
        _legacy(ctx)
    panel.act("leave")
    return max(due, ctx.instant() + timedelta(seconds=1))
