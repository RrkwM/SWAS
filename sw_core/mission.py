"""Inventory and reconcile one day's list. Combat decisions belong to the host."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from msgspec.structs import replace

from sw_core.contracts import Takeover
from sw_core.foreground import View, Visit
from sw_core.light import Round, perform
from sw_core.state import DailySnapshot, MissionRow


@dataclass(frozen=True)
class Options:
    claim_rows: bool = False
    claim_tiers: bool = False
    summon_unknown: bool = False
    enhance_rune: bool = False


@dataclass(frozen=True)
class Line:
    row: MissionRow
    button: tuple[int, int, int, int]


def _cy(box):
    return box[1] + box[3] // 2


def _cx(box):
    return box[0] + box[2] // 2


def visible(view: View) -> dict[str, Line]:
    """Join title, optional split fraction and one status button on their common baseline."""
    catalog = view.spec.catalog
    targets, layout = catalog["targets"], catalog["list"]
    labels = view.items("names")
    found, completed = {}, []
    for state, button in sorted(view.items("states"), key=lambda pair: _cy(pair[1])):
        if not layout["min_y"] <= _cy(button) <= layout["max_y"]:
            continue
        parts = [m for m, box in labels if abs(_cy(box) - _cy(button)) < layout["baseline"]]
        titles = [(m, k) for m in parts for k in (*targets, "luck") if m.groupdict().get(k)]
        counters = [(int(m["current"]), int(m["target"])) for m in parts if m["target"]]
        if not titles:
            continue
        if len(titles) != 1 or len(counters) > 1:
            raise Takeover("AmbiguousMission")
        name, key = titles[0]
        claimed = bool(state["done"])
        suffixes = [m["tier"] or m["suffix"] for m in parts if m["tier"] or m["suffix"]]
        if len(suffixes) > 1 or (key != "luck" and suffixes):
            raise Takeover("AmbiguousLuck")
        if key == "luck":
            tier = len(suffixes[0]) if suffixes else 0
            if not counters and claimed:
                completed.append((tier, button))
                continue
            key = next((k for k in ("luck_one", "luck_two") if counters and targets[k] == counters[0][1]), "")
            if tier and {1: "luck_one", 2: "luck_two"}.get(tier) != key:
                raise Takeover("AmbiguousLuck")
        if not key or key in found or (not counters and not claimed):
            raise Takeover("MissingMissionProgress")
        current, target = counters[0] if counters else (targets[key], targets[key])
        if target != targets[key] or current > target or bool(state["go"]) != (current < target):
            raise Takeover("MissionProgressMismatch")
        dungeon = catalog["conquerors"].get(name["essence"], "")
        if key == "essence" and not dungeon:
            raise Takeover("UnknownEssence")
        found[key] = Line(MissionRow(current, target, claimed, dungeon), button)
    # A pair of darkened luck rows can lose both suffixes. A lone row needs its own evidence.
    for pos, (tier, button) in enumerate(completed, 1):
        rank = tier or (pos if len(completed) == 2 else 0)
        key = {1: "luck_one", 2: "luck_two"}.get(rank)
        if len(completed) > 2 or key in found or (len(completed) == 2 and rank != pos):
            raise Takeover("AmbiguousLuck")
        if key:
            found[key] = Line(MissionRow(targets[key], targets[key], True), button)
    if not found:
        raise Takeover("NoMissionRows")
    return found


def rewards(view: View) -> tuple[int, dict[str, bool]]:
    """Assign each visible check to its own icon between the score and the shared button."""
    scores, buttons = view.items("score"), view.items("tier")
    if len(scores) != 1 or len(buttons) != 1:
        raise Takeover("MissingDayScore")
    score, dial = scores[0]
    state, button = buttons[0]
    points = int(score[1])
    tiers = view.spec.catalog["tiers"]
    strip = view.spec.catalog["strip"]
    pitch = (_cx(button) - _cx(dial)) / strip["steps"]
    if points > tiers[-1] or not strip["min_pitch"] < pitch < strip["max_pitch"]:
        raise Takeover("InvalidDayScore")
    claimed = {str(t): False for t in tiers}
    for box in view.boxes("checks"):
        distance = (_cx(button) - _cx(box)) / pitch - strip["end"]
        index = round(distance)
        if not 0 <= index < len(tiers) or abs(distance - index) > strip["tolerance"]:
            raise Takeover("UnplacedCheck")
        tier = tiers[-1 - index]
        if tier > points or claimed[str(tier)]:
            raise Takeover("UnexpectedCheck")
        claimed[str(tier)] = True
    due = any(t <= points and not claimed[str(t)] for t in tiers)
    if bool(state["available"]) != due or bool(state["complete"]) != all(claimed.values()):
        raise Takeover("RewardStateMismatch")
    return points, claimed


def _pages(panel):
    """Start where the panel actually is, including after a claim has reordered the list."""
    jitter = panel.catalog["list"]["jitter"]
    page = visible(panel.view("list"))
    yield page
    for direction in ("forward", "backward"):
        for _ in panel.catalog["targets"]:
            panel.act(direction, lambda v: not v.has("detail"))
            current = visible(panel.view("list"))
            common = current.keys() & page.keys()
            if not common or any(current[k].row != page[k].row for k in common):
                raise Takeover("MissionOverlapLost")
            if current.keys() == page.keys() and all(
                abs(_cy(current[k].button) - _cy(page[k].button)) <= jitter for k in common
            ):
                break
            page = current
            yield page
        else:
            raise Takeover("MissionScrollLimit")


def _press(ctx, key, row, *, claim=False):
    panel = ctx.panel
    for page in _pages(panel):
        if key not in page:
            continue
        line = page[key]
        if line.row != row or row.claimed or claim != (row.current == row.target):
            raise Takeover("MissionChanged")
        x, y, w, h = line.button

        def same(view):
            fresh = visible(view).get(key)
            return not view.has("detail") and fresh == line

        if claim:
            ctx.begin("claim/" + key)
        mx, my = panel.catalog["list"]["margin"]
        panel.act("row" if claim else "show", same, restrict=(x - mx, y - my, w + 2 * mx, h + 2 * my))
        return
    raise Takeover("MissionDisappeared")


def scan(ctx: Visit) -> DailySnapshot:
    panel = ctx.panel
    points, tiers = rewards(panel.view("list"))
    rows = {}
    for page in _pages(panel):
        for key, line in page.items():
            if rows.setdefault(key, line.row) != line.row:
                raise Takeover("UnstableMission")
        if rows.keys() == panel.catalog["targets"].keys():
            break
    else:
        raise Takeover("IncompleteMission")
    first, second = rows["luck_one"], rows["luck_two"]
    if first.current != min(first.target, second.current):
        raise Takeover("LuckMismatch")
    essence = rows["essence"]
    if essence.current < essence.target:
        _press(ctx, "essence", essence)
        detail = panel.view("detail").match("dungeon")
        panel.act("cancel")
        if not detail or tuple(map(int, detail.groups()[1:])) != (
            essence.target,
            essence.current,
            essence.target,
        ):
            raise Takeover("EssenceProgressMismatch")
        dungeon = panel.catalog["dungeons"].get(detail[1])
        if not dungeon or (essence.dungeon and essence.dungeon != dungeon):
            raise Takeover("UnknownEssence")
        rows["essence"] = replace(essence, dungeon=dungeon)
    if rewards(panel.view("list")) != (points, tiers):
        raise Takeover("UnstableScore")
    stamp = ctx.instant()
    snapshot = DailySnapshot(
        ctx.day, int(stamp.timestamp()), int(ctx.midnight.timestamp()), rows, points, tiers
    )
    if not snapshot.valid(stamp, panel.catalog):
        raise Takeover("InvalidMission")
    _check_receipts(ctx, snapshot)
    return snapshot


def _check_receipts(ctx, snapshot):
    """A later scan cannot erase a confirmed payment or claim, even after a restart."""
    previous = ctx.ledger.daily or ctx.ledger.daily_floor
    if previous and previous.day == ctx.day:
        if (
            snapshot.observed_at < previous.observed_at
            or snapshot.points < previous.points
            or any(ok and not snapshot.rewards.get(t) for t, ok in previous.rewards.items())
        ):
            raise Takeover("TierRegressed")
        for key, old in previous.rows.items():
            row = snapshot.rows.get(key)
            if (
                not row
                or row.target != old.target
                or row.current < old.current
                or row.dungeon != old.dungeon
                or (old.claimed and not row.claimed)
            ):
                raise Takeover("MissionRegressed")
    for key, row in snapshot.rows.items():
        claim = ctx.receipt(key)
        if claim and claim.day == ctx.day and (not row.claimed or snapshot.points < claim.values["points"]):
            raise Takeover("ClaimRegressed")
        if key in ("summon", "enhance"):
            for rank in range(row.current + 1, row.target + 1):
                paid = ctx.receipt(key + str(rank))
                if paid and paid.day == ctx.day:
                    raise Takeover("MissionRegressed")
    tiers = ctx.receipt("tiers")
    if (
        tiers
        and tiers.day == ctx.day
        and (
            snapshot.points < tiers.values["points"]
            or any(int(t) <= tiers.values["points"] and not ok for t, ok in snapshot.rewards.items())
        )
    ):
        raise Takeover("TierRegressed")


def _light(ctx, snapshot, key, budget):
    panel = ctx.panel
    gap = snapshot.rows[key].target - snapshot.rows[key].current
    for _ in range(gap):
        row = snapshot.rows[key]
        ticket = key + str(row.current + 1)
        _check_receipts(ctx, snapshot)
        _press(ctx, key, row)
        evidence = perform(ctx, key, row, budget)
        panel.act("open")
        updated = scan(ctx)
        if not evidence:
            ctx.save(daily=updated)
            return updated
        if replace(row, current=row.current + 1) != updated.rows[key]:
            raise Takeover("UnconfirmedProgress")
        ctx.finish(daily=updated, receipts=ctx.record(ticket, "paid", **evidence))
        snapshot = updated
    return snapshot


def _claim(ctx, snapshot):
    for _ in snapshot.rows:
        candidate = next(
            (k for k, r in snapshot.rows.items() if r.current == r.target and not r.claimed), None
        )
        if not candidate:
            break
        _press(ctx, candidate, snapshot.rows[candidate], claim=True)
        updated = scan(ctx)
        if not updated.rows[candidate].claimed or updated.points < min(
            ctx.panel.catalog["tiers"][-1], snapshot.points + 1
        ):
            raise Takeover("UnconfirmedClaim")
        ctx.finish(
            may_credit_energy=True,
            daily=updated,
            receipts=ctx.record(candidate, "claimed", points=updated.points),
        )
        snapshot = updated
    return snapshot


def visit(ctx: Visit, options: Options) -> datetime:
    panel = ctx.panel
    if any(type(value) is not bool for value in vars(options).values()):
        raise Takeover("InvalidMissionPermit")
    previous = ctx.ledger.daily or ctx.ledger.daily_floor
    if previous and previous.day > ctx.day:
        raise Takeover("InvalidClock")
    ctx.save(daily=None, daily_floor=previous if previous and previous.day == ctx.day else None)
    panel.go("home")
    panel.act("open")
    snapshot = scan(ctx)
    ctx.save(daily=snapshot, daily_floor=None)
    budget = Round()
    if options.summon_unknown:
        snapshot = _light(ctx, snapshot, "summon", budget)
    if options.enhance_rune:
        snapshot = _light(ctx, snapshot, "enhance", budget)
    if options.claim_rows:
        snapshot = _claim(ctx, snapshot)
    if options.claim_tiers and any(
        int(t) <= snapshot.points and not claimed for t, claimed in snapshot.rewards.items()
    ):
        ctx.begin("tiers")
        panel.act(
            "tiers", lambda v: not v.has("detail") and rewards(v) == (snapshot.points, snapshot.rewards)
        )
        updated = scan(ctx)
        if updated.points != snapshot.points or not all(
            claimed for tier, claimed in updated.rewards.items() if int(tier) <= snapshot.points
        ):
            raise Takeover("UnconfirmedTier")
        ctx.finish(
            may_credit_energy=True,
            daily=updated,
            receipts=ctx.record("tiers", "claimed", points=updated.points),
        )
    panel.act("close")
    # Use the final rescan, including any claims made in this visit. Other
    # independently scheduled activities can finish incomplete rows later.
    final = ctx.ledger.daily
    if all(row.claimed for row in final.rows.values()) and all(final.rewards.values()):
        return ctx.midnight
    return min(ctx.midnight, ctx.instant() + timedelta(minutes=panel.catalog["recheck_minutes"]))
