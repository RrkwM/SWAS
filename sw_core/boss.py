"""Daily PvE attempts. Never infer remaining attempts from the global HP bar."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core.contracts import Takeover
from sw_core.foreground import View, Visit, allocation, reserve_daily
from sw_core.state import StateStore


@dataclass(frozen=True)
class Options:
    mode: str = "single"
    fill_empty: bool = False


def reserve(store: StateStore, task: str, enabled: bool, now: datetime, catalog: dict):
    """Synchronize even if a farm runs first or the player disables the boss while idle."""
    if type(enabled) is not bool:
        raise Takeover("InvalidReservation")
    return reserve_daily(
        store,
        task,
        now,
        "attempts",
        ceiling=catalog["attempts"],
        limit=catalog["attempts"] if enabled else 0,
        unit=catalog["unit"],
    )


def _numbers(view: View, key: str):
    # A partial match can silently drop a leading digit. The entire bounded
    # row must agree, including on the score screen and the reward breakdown.
    complete = view.match(key)
    if not complete:
        raise Takeover("UnclearBossReading")
    return tuple(int(v) for v in complete.groups())


def _mode(view):
    one, many = view.boxes("single"), view.boxes("triple")
    if len(one) + len(many) > 1:
        raise Takeover("AmbiguousBattleMode")
    return "triple" if many else "single" if one else "unlabeled"


def _left(view):
    (left,) = _numbers(view, "attempts")
    if left > view.spec.catalog["attempts"]:
        raise Takeover("InvalidAttempts")
    return left


def _funds(ctx: Visit, view, count):
    energy, capacity = _numbers(view, "energy")
    if capacity > 0 and ctx.available(energy) >= count * view.spec.catalog["unit"]:
        return energy, capacity
    return None


def _team(view: View, count):
    """A label, a currency/price template and all native team counters must agree."""
    minimum, size = view.spec.catalog["min_team"], view.spec.catalog["team"]
    triple = count == view.spec.catalog["attempts"]
    if (
        len(view.boxes("once")) != int(not triple)
        or len(view.boxes("multiple")) != int(triple)
        or len(view.boxes("start_one")) != int(not triple)
        or len(view.boxes("start_three")) != int(triple)
    ):
        raise Takeover("WrongBossQuote")
    total, capacity = _numbers(view, "members")
    if capacity != size or (total != 0 and not minimum <= total <= size):
        raise Takeover("IncompleteTeam")
    selected = 1
    cards = (total,)
    if triple:
        positions = [i for i in range(1, count + 1) if view.has(f"slot{i}")]
        if len(positions) != 1:
            raise Takeover("UnverifiedTeamTab")
        selected = positions[0]
        readings = [_numbers(view, f"card{i}") for i in range(1, count + 1)]
        cards = tuple(n for n, _ in readings)
        if any(limit != size or (n and not minimum <= n <= size) for n, limit in readings):
            raise Takeover("IncompleteTeam")
        if cards[selected - 1] != total:
            raise Takeover("TeamCountChanged")
    return cards, selected


def _score(view, count, *, rewards=False):
    if rewards:
        if count == 1 or not view.has("last") or len(view.boxes("reward_x")) != 1:
            raise Takeover("IncompleteRewards")
        prefix = "row"
    else:
        if view.has("top") != (count > 1) or view.has("bottom") != (count == 1):
            raise Takeover("MismatchedScore")
        if count == 1:
            return _numbers(view, "damage")
        prefix = "column"
    return tuple(_numbers(view, f"{prefix}{i}")[0] for i in range(1, count + 1))


def _record(ctx, left, status, due, *, debit=None, **evidence):
    changes = dict(
        receipts=ctx.record("attempts", status, due, left=left, **evidence),
        foreground=allocation(ctx.ledger, ctx.task, left * ctx.panel.catalog["unit"]),
    )
    if status == "credited":
        ctx.finish(**changes, **debit)
    else:
        ctx.save(**changes)


def _form(ctx, count, allow_fill):
    panel = ctx.panel
    squad = _team(panel.view("ready"), count)
    if not any(squad[0]) and allow_fill:
        panel.act("fill", lambda v: _team(v, count) == squad and v.has("auto"))
        squad = _team(panel.view("ready"), count)
    cards, selected = squad
    if not all(cards) or selected != 1:
        raise Takeover("CheckBossFormation")
    if count > 1:
        for index, command in enumerate(("second", "third"), start=2):
            panel.act(command, lambda v: _team(v, count) == squad and v.has(f"team{index}"))
            squad = _team(panel.view("ready"), count)
            if squad != (cards, index):
                raise Takeover("UnverifiedTeamSwitch")
    return squad


def _fight(ctx, count, squad):
    panel = ctx.panel
    ctx.begin("attempt")
    dest = panel.act("start_one" if count == 1 else "start_three", lambda v: _team(v, count) == squad)
    if dest == "movie":
        panel.act("skip")
    scores = _score(panel.view("score"), count)
    result = panel.act("collect", lambda v: _score(v, count) == scores)
    if count == 1 and result == "one":
        panel.act("confirm", lambda v: len(v.boxes("confirm")) == 1)
    elif count > 1 and result == "three":
        panel.act("close_loot", lambda v: _score(v, count, rewards=True) == scores)
    else:
        raise Takeover("WrongRewardMode")
    panel.act("return_detail", lambda v: _score(v, count) == scores)


def visit(ctx: Visit, options: Options) -> datetime:
    if options.mode not in ("single", "triple") or type(options.fill_empty) is not bool:
        raise Takeover("InvalidBossPlan")
    panel = ctx.panel
    count = panel.catalog["attempts"] if options.mode == "triple" else 1
    previous = ctx.receipt("attempts")
    if previous and previous.day == ctx.day and previous.values.get("left") == 0:
        return ctx.midnight
    panel.go("map")
    if panel.act("enter", lambda v: len(v.boxes("enter")) == 1) == "hint":
        panel.act("guide", lambda v: v.has("triple"))
    detail = panel.view("detail")
    left = _left(detail)
    if previous and previous.day == ctx.day and left > previous.values["left"]:
        raise Takeover("AttemptsIncreased")
    retry = min(ctx.midnight, ctx.instant() + timedelta(minutes=15))
    # A retained triple selection disables the fight button at 1/3 or 2/3.
    # Its dropdown is still active. Check the button in the requested mode.
    mode = _mode(detail)
    if left >= count and mode not in (options.mode, "unlabeled") and _funds(ctx, detail, count):
        panel.act(
            "open_one" if mode == "single" else "open_three", lambda v: _left(v) == left and _mode(v) == mode
        )
        panel.act("choose_one" if options.mode == "single" else "choose_three")
        detail = panel.view("detail")
        if _mode(detail) != options.mode or _left(detail) != left:
            raise Takeover("UnverifiedModeChange")
    if left < count or not detail.has("fight") or not _funds(ctx, detail, count):
        due = ctx.midnight if left < count else retry
        _record(ctx, left, "complete" if not left else "deferred", due)
        panel.act("close", lambda v: _left(v) == left)
        return due
    _record(ctx, left, "observed", retry)
    # Older single-attempt screens have no mode dropdown. The native button quote
    # and the actual team counts below remain mandatory before the first paid tap.
    before = None

    def quote(view):
        nonlocal before
        before = _funds(ctx, view, count)
        return (
            before is not None
            and _left(view) == left
            and _mode(view) in (options.mode, "unlabeled")
            and len(view.boxes("fight")) == 1
        )

    panel.act("prepare", quote)
    squad = _form(ctx, count, options.fill_empty)
    _fight(ctx, count, squad)
    final = panel.view("detail")
    after = _left(final)
    if after != left - count:
        raise Takeover("UnverifiedBossDebit")
    due = min(ctx.midnight, ctx.instant() + timedelta(seconds=35)) if after else ctx.midnight
    energy = _numbers(final, "energy")
    cost = count * panel.catalog["unit"]
    debit = ctx.debit(before, energy, cost)
    _record(ctx, after, "credited", due, debit=debit, previous=before[0], energy=energy[0], cost=cost)
    panel.act("close", lambda v: _left(v) == after)
    return due
