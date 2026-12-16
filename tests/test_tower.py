"""Tower commitments, guarded inputs, immutable receipts and calendar boundaries."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from msgspec.structs import replace

from sw_core import tower, tower_screen
from sw_core.contracts import LedgerError, Takeover
from sw_core.cycles import calendar_window
from sw_core.resources import BUNDLE, read_manifest
from sw_core.state import TowerProgress
from tests.memory import active_ticket
from tests.test_arena import NOW, Frame, Simulation, workflow


class TowerSimulation(Simulation):
    def checked(self, step, verify, *, restrict=None):
        if self.frames[0].kind == "boundary" and step.source == "won":
            self.frames[0].kind = "won"
        return super().checked(step, verify, restrict=restrict)


class TowerFrame(Frame):
    def match(self, names):
        if self.kind == "board":
            for key in ("normal", "hard"):
                if key in self.rects and self.spec.scenes[key] in names:
                    return self.spec.scenes[key], [1, 1, 1, 1]
        if self.kind == "boundary" and self.spec.scenes["won"] in names:
            return self.spec.scenes["won"], [1, 1, 1, 1]
        return super().match(names)


def simulate(*, energy=184, batch=None, reserve=0, width=1280, series=False, first=21, price=4):
    spec = workflow("tower")
    label = "困难" if series else "普通"
    mode = "hard" if series else "normal"
    size = spec.catalog["segment"] if series else 1
    last = first + size - 1
    after = energy - size * price

    def frame(kind, **fields):
        picture = TowerFrame(spec, kind, width)
        picture.fields.update(fields)
        return picture

    def board(floor, water):
        f = frame("board", floor=str(floor), energy=f"{water}/180", energy_check=f"{water}/180")
        return f.set(mode, f.box(198, 630)).set("focus", f.box(603, 611)).set("board_x", f.box(1093, 59))

    a = frame("world")
    a.set("entry", a.box(309, 633))
    choice = frame("choice")
    choice.set("title", a.box(410, 163)).set("peer", a.box(812, 163)).set("card", a.box(410, 373))
    ready = frame(
        "ready", prepared=f"试炼之塔 - {first}层", cost=str(price), cost_check=str(price), end=f"({last}层)"
    )
    ready.set("team", *(a.box(50 + i * 98, 147) for i in range(5)))
    for key, dx, y in (("start", 198, 514), ("bolt", 216, 469), ("series", 195, 603), ("ready_x", 65, 10)):
        ready.set(key, (width - dx, y, 56, 30))
    title = f"试炼之塔 {last}层({label})"
    won = frame("won", result=title).set("prize", a.box(610, 241))
    box = frame("chest", result=title).set("lock", a.box(600, 393))
    award = frame("multi" if series else "single").set("confirm", a.box(612, 570))
    ending = frame("ending", result=title, settled=f"{after}/180")
    ending.set("stop", a.box(843, 375)).set("next", a.box(380, 375)).set("balance", (45, 602, 34, 42))
    if series:
        award.tokens["awards"] = [
            (f"{first + i}层", a.box(324 + 131 * (i % 5), 256 + 110 * (i // 5))) for i in range(size)
        ]
        won.kind = "boundary"
    frames = [
        a,
        choice,
        board(first, energy),
        ready,
        frame("running" if series else "automatic"),
        won,
        box,
        award,
        ending,
        board(last + 1, after),
        frame("world"),
    ]
    sim = TowerSimulation("tower", "ToA", frames, batch=batch, reserve=reserve)
    sim.manifest.battle = SimpleNamespace(catalog=read_manifest(BUNDLE)["battle"]["catalog"])
    return sim


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("series", [False, True])
def test_one_receipt_per_invocation(width, series):
    sim = simulate(width=width, series=series)
    option = tower.Options(0, 35, strategy="adaptive") if series else tower.Options(31)
    due = tower.visit(sim.ctx, option)
    mode = "hard" if series else "normal"
    assert NOW < due < NOW + timedelta(minutes=1)
    assert sim.state.pending is None and sim.state.tower[mode].floor == (30 if series else 21)
    assert sim.ctx.receipt(mode).values["cost"] == (40 if series else 4)
    assert sim.calls.count("autoRun" if series else "launch") == 1
    assert sim.calls[-2:] == ["halt", "leave"]


@pytest.mark.parametrize(
    "opts",
    [
        tower.Options(True),
        tower.Options(-1),
        tower.Options(1, 2, ("normal", "normal")),
        tower.Options(1, 2, ("hard", "hell")),
        tower.Options(strategy="unknown"),
    ],
)
def test_invalid_policy_never_enters(opts):
    sim = simulate()
    with pytest.raises(Takeover, match="InvalidTowerPolicy"):
        tower.visit(sim.ctx, opts)
    assert not sim.calls


def test_disabled_and_completed_difficulty_make_no_inputs():
    sim = simulate()
    window = calendar_window(NOW, "tower")
    assert tower.visit(sim.ctx, tower.Options()) == window.due
    sim.ctx.save(tower={"normal": TowerProgress(window.start, 24, int(NOW.timestamp()))})
    assert tower.visit(sim.ctx, tower.Options(24)) == window.due
    assert sim.calls == []
    assert list(tower._targets(sim.ctx, calendar_window(window.due, "tower"), tower.Options(24))) == [
        ("normal", 24)
    ]


def test_near_both_reset_boundaries_and_background_recheck_yields_before_navigation():
    soon = replace(active_ticket(NOW), due=int(NOW.timestamp()) + 60)
    sim = simulate(batch=soon)
    due = tower.visit(sim.ctx, tower.Options(41))
    assert due.timestamp() > soon.due and not sim.calls
    for now in (NOW.replace(day=15, hour=12, minute=59), NOW.replace(hour=23, minute=59)):
        sim = simulate()
        sim.ctx.now = sim.ctx._last = now
        sim.ctx.midnight = (now + timedelta(days=1)).replace(hour=0, minute=0)
        due = tower.visit(sim.ctx, tower.Options(31))
        assert due == now + timedelta(minutes=1) and not sim.calls


def test_energy_commitments_cancel_and_native_segment_is_excluded_for_online():
    sim = simulate(batch=active_ticket(NOW), reserve=30, energy=105)
    sim.frames[4:] = [sim.frames[2], sim.frames[-1]]
    due = tower.visit(sim.ctx, tower.Options(40, strategy="adaptive"))
    assert due == NOW + timedelta(minutes=15) and sim.calls[-2:] == ["cancel", "leave"]
    assert not sim.state.pending and not sim.state.tower
    sim = simulate(batch=active_ticket(NOW), reserve=30, energy=106)
    tower.visit(sim.ctx, tower.Options(40, strategy="adaptive"))
    assert "autoRun" not in sim.calls and sim.state.front_spent == 4


@pytest.mark.parametrize("change", ["forbidden", "double", "price", "prepared", "team", "energy", "zero"])
def test_positive_mode_team_and_price_proofs_required_before_commit(change):
    sim = simulate()
    board, ready = sim.frames[2:4]
    if change in ("forbidden", "double"):
        board.set("forbidden" if change == "forbidden" else "hard", board.box(197, 630))
    elif change == "price":
        ready.fields["cost_check"] = "54"
    elif change == "prepared":
        ready.fields["prepared"] = "试炼之塔-22层"
    elif change == "team":
        ready.rects["team"].pop()
    elif change == "energy":
        board.fields["energy_check"] = "84/180"
    else:
        ready.fields.update(cost="0", cost_check="0")
    with pytest.raises(Takeover):
        tower.visit(sim.ctx, tower.Options(24))
    assert not sim.state.pending and "launch" not in sim.calls


@pytest.mark.parametrize("where", ["launch", "result", "defeat", "debit", "floor", "stop", "period"])
def test_unexplained_input_keeps_lock_and_never_retries(where):
    sim = simulate()
    if where == "launch":
        sim.before["launch"] = lambda f: f.fields.update(cost="6", cost_check="6")
    elif where == "result":
        sim.frames[5].fields["result"] = "试炼之塔21层(困难)"
    elif where == "defeat":
        sim.frames[5].kind = "lost"
    elif where == "debit":
        sim.frames[8].fields["settled"] = "174/180"
    elif where == "floor":
        sim.frames[9].fields["floor"] = "23"
    elif where == "stop":
        sim.frames[8].rects["stop"] = sim.frames[8].rects["next"]
    else:
        sim.before["launch"] = lambda f: setattr(sim.ctx, "clock", lambda: NOW.replace(month=1, year=2027))
    with pytest.raises(Takeover):
        tower.visit(sim.ctx, tower.Options(24))
    assert sim.state.pending and not sim.state.tower and sim.calls.count("launch") <= 1
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        sim.resume()


@pytest.mark.parametrize("problem", ["missing", "duplicate", "wrong", "outside"])
def test_group_labels_must_correspond_to_each_slot(problem):
    sim = simulate(series=True)
    row = sim.frames[7]
    tokens = row.tokens["awards"]
    if problem == "missing":
        tokens.pop()
    if problem == "duplicate":
        tokens[2] = tokens[1]
    if problem == "wrong":
        tokens[3] = ("41层", tokens[3][1])
    if problem == "outside":
        tokens[1] = ("22层", row.box(100, 400))
    with pytest.raises(Takeover):
        tower_screen.rewards(row.view(), tower_screen.Quote(21, 4, 30))


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        (("normal",), [("normal", 21)]),
        (("hard",), [("hard", 27)]),
        (("hard", "normal"), [("hard", 27), ("normal", 21)]),
        ((), []),
    ],
)
def test_only_explicit_difficulties_are_selected(order, expected):
    assert tower.Options(21, 27, order).selected() == expected
    assert not tower.Options(0, 0, order).selected()


def test_single_selection_and_monthly_rollover_leave_the_other_progress_alone():
    sim = simulate()
    period = calendar_window(NOW, "tower")
    prior = NOW.replace(month=11)
    other = TowerProgress(period.start, 50, int(NOW.timestamp()))
    sim.ctx.save(
        tower={
            "hard": other,
            "normal": TowerProgress(calendar_window(prior, "tower").start, 33, int(prior.timestamp())),
        }
    )
    assert tower.visit(sim.ctx, tower.Options(21, 91, ("normal",))) == period.due
    assert sim.state.tower["hard"] == other
    assert sim.state.tower["normal"] == TowerProgress(period.start, 21, int(NOW.timestamp()))
    assert "openMenu" not in sim.calls


@pytest.mark.parametrize("first,target", [(12, 21), (15, 20), (20, 20), (21, 29), (30, 45)])
def test_native_segment_never_starts_mid_series_or_exceeds_goal(first, target):
    sim = simulate(first=first)
    tower.visit(sim.ctx, tower.Options(target, strategy="adaptive"))
    assert sim.calls.count("launch") == 1 and "autoRun" not in sim.calls
    assert sim.ctx.receipt("normal").values["count"] == 1


@pytest.mark.parametrize("ending", ["(29层)", "(31层)", "(30层) 额外", ""])
def test_native_segment_must_match_read_quote_before_payment(ending):
    sim = simulate(series=True)
    sim.frames[3].fields["end"] = ending
    with pytest.raises(Takeover):
        tower.visit(sim.ctx, tower.Options(0, 30, ("hard",), "adaptive"))
    assert not sim.state.pending and not {"autoRun", "launch"}.intersection(sim.calls)


def test_terminal_stamp_requires_correct_difficulty_and_an_exact_floor():
    for label in ("21", "20", ""):
        sim = simulate()
        final = sim.frames[9]
        final.rects.pop("focus")
        final.set("stamp", final.box(610, 598))
        final.fields["prior"] = label
        if label == "21":
            tower.visit(sim.ctx, tower.Options(21))
            assert sim.state.tower["normal"].floor == 21
        else:
            with pytest.raises(Takeover, match="MissingTowerProgress|UnreadableTowerField"):
                tower.visit(sim.ctx, tower.Options(21))
            assert sim.state.pending and not sim.state.tower


def test_low_energy_rejects_entire_segment_without_falling_back():
    sim = simulate(series=True, energy=69, reserve=30)
    sim.frames[4:] = [sim.frames[2], sim.frames[-1]]
    due = tower.visit(sim.ctx, tower.Options(0, 31, ("hard",), "adaptive"))
    assert NOW < due < sim.ctx.midnight and sim.calls[-2:] == ["cancel", "leave"]
    assert not sim.state.pending and not sim.state.tower
    assert not {"launch", "autoRun"}.intersection(sim.calls)


def test_foreground_debit_during_a_minimized_batch_is_not_charged_twice():
    sim = simulate(batch=active_ticket(NOW))
    sim.frames[9].fields.update(energy="172/180", energy_check="172/180")
    tower.visit(sim.ctx, tower.Options(21))
    assert sim.state.paid_floor == 2 and sim.state.front_spent == 4
    assert sim.ctx.receipt("normal").values["energy"] == 172
    assert sim.state.batch.ticket == "ticket"


def test_unexplained_second_debit_keeps_tower_intent():
    sim = simulate(batch=active_ticket(NOW, pool="dimension"))
    sim.frames[9].fields.update(energy="172/180", energy_check="172/180")
    with pytest.raises(Takeover, match="ChangedTowerBalance"):
        tower.visit(sim.ctx, tower.Options(21))
    assert sim.state.pending and not sim.state.tower


def test_reject_hell_at_selector_and_at_preparation():
    sim = simulate()
    with pytest.raises(Takeover, match="ForbiddenTower"):
        tower_screen.select(sim.ctx.panel, "hell")
    assert not sim.calls
    prep = sim.frames[3]
    prep.set("forbidden", prep.box(520, 12))
    with pytest.raises(Takeover, match="ForbiddenTower"):
        tower.visit(sim.ctx, tower.Options(21))
    assert not sim.state.pending and "launch" not in sim.calls


def test_future_or_wrong_month_progress_never_grants_a_clear():
    sim = simulate()
    window = calendar_window(NOW, "tower")
    sim.ctx.save(tower={"normal": TowerProgress(window.start - 1, 35, int(NOW.timestamp()))})
    with pytest.raises(Takeover, match="InvalidTowerProgress"):
        tower.visit(sim.ctx, tower.Options(21))
    assert not sim.calls
    sim.ctx.save(tower={"normal": TowerProgress(window.start, 35, int(NOW.timestamp()) + 1)})
    with pytest.raises(Takeover, match="InvalidClock"):
        sim.resume()


def test_reject_duplicate_team_marks_even_when_their_x_sort_order_is_interleaved():
    sim = simulate()
    ready = sim.frames[3]
    ready.set(
        "team", *(ready.box(x, y) for x, y in ((100, 140), (102, 280), (104, 140), (203, 140), (281, 280)))
    )
    with pytest.raises(Takeover, match="IncompleteTowerTeam"):
        tower.visit(sim.ctx, tower.Options(21))
    assert "launch" not in sim.calls


def test_calibration_flag_and_authorized_artifact_are_both_required():
    sim = simulate()
    ready = sim.frames[3]
    reads = ready.spec.reads
    ready.spec = replace(ready.spec, reads={**reads, "cost": replace(reads["cost"], calibrated=False)})
    sim.ctx.panel.spec = ready.spec
    with pytest.raises(Takeover, match="UncalibratedTowerField"):
        tower.visit(sim.ctx, tower.Options(21))
    assert not sim.state.pending and "launch" not in sim.calls


def test_aware_time_required_and_task_adapter_preserves_a_single_choice():
    from module.tasks.tower import TowerTasks

    sim = simulate()
    sim.ctx.clock = lambda: NOW.replace(tzinfo=None)
    with pytest.raises(Takeover, match="ReinspectClock"):
        tower.visit(sim.ctx, tower.Options(21))
    assert not sim.calls
    calls = []
    params = SimpleNamespace(NormalTarget=21, HardTarget=31, TowerOrder=("Hard",), Strategy="single")
    config = SimpleNamespace(Tower=params, inspect_front=lambda *args: calls.append(args))
    TowerTasks(config, None).climb()
    assert calls == [("tower", tower.visit, tower.Options(21, 31, ("hard",), "single"))]


@pytest.mark.parametrize("point", ["prepare", "halt"])
def test_repeat_can_charge_between_two_views_of_the_same_tower_scene(point):
    sim = simulate(batch=active_ticket(NOW))
    if point == "prepare":
        sim.before[point] = lambda f: f.fields.update(energy="176/180", energy_check="176/180")
        sim.frames[8].fields.update(settled="172/180")
    else:
        sim.before[point] = lambda f: f.fields.update(settled="172/180")
    sim.frames[9].fields.update(energy="172/180", energy_check="172/180")
    tower.visit(sim.ctx, tower.Options(21))
    assert not sim.state.pending and sim.state.batch.ticket == "ticket"
    assert sim.state.front_spent == 4 and sim.state.paid_floor == 2
    assert sim.ctx.receipt("normal").values["before"] == (176 if point == "prepare" else 184)


@pytest.mark.parametrize("point", ["prepare", "halt"])
def test_tower_rechecks_below_cap_regen_on_the_input_frame(point):
    sim = simulate(energy=130)
    if point == "prepare":
        sim.before[point] = lambda f: f.fields.update(energy="131/180", energy_check="131/180")
        sim.frames[8].fields.update(settled="127/180")
    else:
        sim.before[point] = lambda f: f.fields.update(settled="127/180")
    sim.frames[9].fields.update(energy="127/180", energy_check="127/180")
    tower.visit(sim.ctx, tower.Options(21))
    assert not sim.state.pending and sim.ctx.receipt("normal").values["energy"] == 127


@pytest.mark.parametrize("point", ["prepare", "halt", "after"])
def test_tower_rejects_capacity_changes_on_every_observation(point):
    sim = simulate(batch=active_ticket(NOW))
    if point == "prepare":
        sim.before[point] = lambda f: f.fields.update(energy="184/181", energy_check="184/181")
    elif point == "halt":
        sim.before[point] = lambda f: f.fields.update(settled="180/181")
    else:
        sim.frames[9].fields.update(energy="180/181", energy_check="180/181")
    with pytest.raises(Takeover, match="ChangedTowerBalance"):
        tower.visit(sim.ctx, tower.Options(21))
    assert bool(sim.state.pending) == (point != "prepare")


def test_one_unpaid_repeat_cannot_fund_two_debits_between_confirmation_frames():
    sim = simulate(batch=active_ticket(NOW, progress=9))
    sim.before["halt"] = lambda f: f.fields.update(settled="172/180")
    sim.frames[9].fields.update(energy="164/180", energy_check="164/180")
    with pytest.raises(Takeover, match="UnverifiedEnergy"):
        tower.visit(sim.ctx, tower.Options(21))
    assert sim.state.pending and not sim.state.tower


@pytest.mark.parametrize("series", [False, True])
@pytest.mark.parametrize("point", ["before", "input", "after"])
def test_revoke_tower_grant_before_launch_or_after_debit(series, point):
    sim = simulate(series=series)
    opts = tower.Options(0, 35, strategy="adaptive") if series else tower.Options(21)
    launch = "autoRun" if series else "launch"
    allowed = point != "before"
    sim.ctx._authorize = lambda: allowed

    def revoke(_frame):
        nonlocal allowed
        allowed = False

    sim.before[launch if point == "input" else "halt"] = revoke
    if point == "after":
        tower.visit(sim.ctx, opts)
        assert sim.calls.count(launch) == 1 and not sim.state.pending and sim.state.tower
    else:
        with pytest.raises(Takeover, match="OrderAuthorizationChanged"):
            tower.visit(sim.ctx, opts)
        assert launch not in sim.calls and not sim.state.tower
        assert bool(sim.state.pending) == (point == "input")


@pytest.mark.parametrize("fresh", [106, 111, 112, 1105])
def test_repeat_credit_cannot_expand_a_launch_grant(fresh):
    sim = simulate(batch=active_ticket(NOW), reserve=30, energy=105)
    sim.frames[4:] = [sim.frames[2], sim.frames[-1]]
    sim.before["prepare"] = lambda f: f.fields.update(energy=f"{fresh}/180", energy_check=f"{fresh}/180")
    if fresh > 111:
        with pytest.raises(Takeover, match="UnverifiedEnergy"):
            tower.visit(sim.ctx, tower.Options(21))
    else:
        tower.visit(sim.ctx, tower.Options(21))
        assert "cancel" in sim.calls
    assert "launch" not in sim.calls and not sim.state.pending and not sim.state.tower
