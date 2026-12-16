"""Monthly reward tower. Yield after one floor or one complete native segment."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core import tower_screen as screen
from sw_core.contracts import Takeover
from sw_core.cycles import calendar_window
from sw_core.foreground import Visit
from sw_core.guild_map import centered, locate
from sw_core.state import TowerProgress


@dataclass(frozen=True)
class Options:
    normal_target: int = 0
    hard_target: int = 0
    order: tuple[str, ...] = ("normal", "hard")
    strategy: str = "single"

    def selected(self):
        levels = {"normal": self.normal_target, "hard": self.hard_target}
        if (
            any(type(n) is not int or n < 0 for n in levels.values())
            or self.strategy not in ("single", "adaptive")
            or type(self.order) is not tuple
            or any(type(k) is not str or k not in levels for k in self.order)
            or len(set(self.order)) != len(self.order)
        ):
            raise Takeover("InvalidTowerPolicy")
        return [(key, levels[key]) for key in self.order if levels[key]]


def _window(ctx, window):
    ctx.check()
    if calendar_window(ctx.instant(), "tower") != window:
        raise Takeover("ExpiredTowerPeriod")


def _defer(ctx, window, *, series=False):
    now = ctx.instant()
    catalog = ctx.panel.catalog
    guard = timedelta(seconds=catalog["segment_seconds" if series else "patrol_seconds"])
    if now + guard >= min(window.due, ctx.midnight):
        return min(window.due, ctx.midnight)
    batch = ctx.ledger.batch
    if batch:
        review = datetime.fromtimestamp(batch.due, now.tzinfo)
        if series or now + guard >= review:
            resume = max(review, now) + timedelta(seconds=catalog["yield_seconds"])
            return min(window.due, ctx.midnight, resume)
    return None


def _resume(ctx, window):
    return min(
        window.due, ctx.midnight, ctx.instant() + timedelta(seconds=ctx.panel.catalog["yield_seconds"])
    )


def _series(ctx, options, window, first, target):
    length = ctx.panel.catalog["segment"]
    return (
        options.strategy == "adaptive"
        and not ctx.ledger.batch
        and first % length == 1
        and first + length - 1 <= target
        and _defer(ctx, window, series=True) is None
    )


def _run(ctx, window, board, bid):
    panel = ctx.panel
    series = bid.size > 1
    ctx.begin_order(board.difficulty)

    def verified(view):
        _window(ctx, window)
        ctx.authorize_order()
        return (
            _defer(ctx, window, series=series) is None
            and ctx.available(board.energy[0]) >= bid.cost
            and screen.quote(view, board.floor, series, panel.catalog) == bid
        )

    scene = panel.act("autoRun" if series else "launch", verified)
    if scene == "manual" and not series:
        scene = panel.act("enable", lambda v: screen.manual(v, bid.floor))
    if scene == ("running" if series else "automatic"):
        scene = panel.wait("segment" if series else "result")
    if scene != ("boundary" if series else "won"):
        raise Takeover("UnverifiedTowerBattle")
    _window(ctx, window)
    return screen.result(panel.view(scene), board.difficulty, bid.last)


def _collect(ctx, board, last, bid):
    panel, difficulty = ctx.panel, board.difficulty

    def confirm_result(view, key):
        screen.result(view, difficulty, last)
        centered(view, key)
        return True

    panel.act("collect", lambda v: confirm_result(v, "prize"))
    scene = panel.act("unlock", lambda v: confirm_result(v, "lock"))
    if scene != ("multi" if bid.size > 1 else "single"):
        raise Takeover("UnexpectedTowerReward")
    labels = screen.rewards(panel.view(scene), bid)
    panel.act(
        "confirmGroup" if scene == "multi" else "confirmItem", lambda v: screen.rewards(v, bid) == labels
    )
    settled = screen.ending(panel.view("ending"), difficulty, last)
    changes = ctx.debit(board.energy, settled, bid.cost)

    def verify_stop(view):
        nonlocal settled, changes
        fresh = screen.ending(view, difficulty, last)
        changes = ctx.observe_energy(settled, fresh, changes)
        settled = fresh
        return True

    panel.act("halt", verify_stop)
    return settled, labels, changes


def _fight(ctx, window, board, target, options):
    panel = ctx.panel
    series = _series(ctx, options, window, board.floor, target)
    initial = board.energy[0]
    changes = {}

    def verify_board(view):
        nonlocal board, changes
        fresh = screen.board(view, board.difficulty)
        if fresh.floor != board.floor:
            return False
        changes = ctx.observe_energy(board.energy, fresh.energy)
        board = fresh
        return True

    panel.act("prepare", verify_board)
    if changes:
        ctx.save(**changes)
    bid = screen.quote(panel.view("ready"), board.floor, series, panel.catalog)
    _window(ctx, window)
    defer = _defer(ctx, window, series=series)
    # A newly observed credit may explain the display, but cannot enlarge the authorization.
    if defer or ctx.available(min(initial, board.energy[0])) < bid.cost:
        panel.act(
            "cancel",
            lambda v: (
                len(v.boxes("ready_x")) == 1 and screen.quote(v, board.floor, series, panel.catalog) == bid
            ),
        )
        return defer or min(window.due, ctx.instant() + timedelta(minutes=panel.catalog["recheck_minutes"]))
    last = _run(ctx, window, board, bid)
    settled, floors, changes = _collect(ctx, board, last, bid)
    after = panel.view(board.difficulty)
    if after.has("focus"):
        current = screen.board(after, board.difficulty)
        if current.floor != last + 1:
            raise Takeover("UnexpectedTowerProgress")
        balance = current.energy
    else:
        if screen.mode(after) != board.difficulty or last not in screen.cleared(after):
            raise Takeover("MissingTowerProgress")
        balance = screen.meter(after)
    _window(ctx, window)
    updates = ctx.observe_energy(settled, balance, changes)
    progress = TowerProgress(window.start, last, int(ctx.instant().timestamp()))
    receipts = ctx.record(
        board.difficulty,
        "won",
        window.due,
        first=floors[0],
        floor=last,
        count=len(floors),
        unit=bid.price,
        cost=bid.cost,
        before=board.energy[0],
        energy=balance[0],
        capacity=balance[1],
    )
    ctx.finish(**updates, tower={**ctx.ledger.tower, board.difficulty: progress}, receipts=receipts)
    return None


def _targets(ctx, window, options):
    for difficulty, target in options.selected():
        progress = ctx.ledger.tower.get(difficulty)
        if progress:
            stamp = datetime.fromtimestamp(progress.observed_at, ctx.now.tzinfo)
            if not progress.floor or calendar_window(stamp, "tower").start != progress.start:
                raise Takeover("InvalidTowerProgress")
            if progress.start == window.start and progress.floor >= target:
                continue
        yield difficulty, target


def visit(ctx: Visit, options: Options) -> datetime:
    window = calendar_window(ctx.instant(), "tower")
    targets = list(_targets(ctx, window, options))
    if not targets:
        return window.due
    if deferred := _defer(ctx, window):
        return deferred
    panel = ctx.panel
    if not locate(panel, ("west", "east"), lambda v: v.has("entry")):
        return min(window.due, ctx.instant() + timedelta(minutes=panel.catalog["recheck_minutes"]))
    _window(ctx, window)
    panel.act("locate", screen.entry)
    panel.act("enter", screen.trial)
    due = window.due
    for index, (difficulty, target) in enumerate(targets):
        _window(ctx, window)
        current = screen.select(panel, difficulty)
        progress = ctx.ledger.tower.get(difficulty)
        if progress and progress.start == window.start and progress.floor >= current.floor:
            raise Takeover("TowerRegressed")
        if current.floor > target:
            # A player may already be beyond this target. Do not synthesize a clear.
            ctx.note(difficulty, "ahead", window.due, ready=current.floor)
            continue
        deferred = _fight(ctx, window, current, target, options)
        if deferred:
            due = deferred
        elif ctx.ledger.tower[difficulty].floor < target or index + 1 < len(targets):
            due = _resume(ctx, window)
        break
    panel.act("leave", screen.leave)
    return due
