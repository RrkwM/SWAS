"""Bounded deficit, game-client repeat commission, and a separate one-battle transaction."""

from dataclasses import replace as configure
from datetime import datetime, timedelta, timezone

import msgspec
import pytest
from msgspec.structs import replace

from sw_core.commission import Commission
from sw_core.contracts import Policy, Screen, Takeover
from sw_core.planning import decide, gap_plan
from sw_core.resources import BUNDLE, Manifest, read_manifest
from sw_core.state import Batch, DailySnapshot, Ledger, MissionRow, StateStore

NOW = datetime(2026, 9, 18, 8, 12, tzinfo=timezone(timedelta(hours=8)))
POLICY = Policy(20, False, False, 0, False, False, False)
SPEC = msgspec.convert(read_manifest(BUNDLE), Manifest)
TASK = "FarmDailyGap"


def daily(now, story=6, essence=0):
    catalog = SPEC.activities["mission"].catalog
    rows = {k: MissionRow(0, target, False) for k, target in catalog["targets"].items()}
    rows["story"] = MissionRow(story, rows["story"].target, False)
    rows["essence"] = MissionRow(essence, rows["essence"].target, False, "Fire")
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return DailySnapshot(
        now.date().isoformat(),
        int(now.timestamp()),
        int(midnight.timestamp()),
        rows,
        0,
        {str(t): False for t in catalog["tiers"]},
    )


def plan(ledger, now=NOW, order=("essence", "story"), story="GarenOutskirts"):
    return gap_plan(
        TASK,
        ledger,
        now,
        SPEC.battle.targets,
        order,
        story,
        55,
        "",
        mission=SPEC.activities["mission"].catalog,
    )


class Port:
    def __init__(self, choice, *, energy=156, capacity=120, price=6, issue="", pool="normal", size=10):
        self.actions = []
        self.issue = issue
        self.scene = "panel"
        self.wallet = dict(energy=energy, capacity=capacity, luck=2, pool=pool)
        self.terms = dict(target=choice, price=price, size=size, floor="row", highest=True, cleared=True)
        self.cleared = False
        self.progress = 1

    def read(self):
        if self.scene == "result":
            return Screen(
                "result",
                self.terms
                | self.wallet
                | dict(sold=False, done=self.progress, progress=self.progress, failed=0),
            )
        if self.cleared and self.issue == "old":
            return Screen("running", {})
        return Screen(self.scene, self.wallet.copy())

    def act(self, command, source, **kw):
        self.actions.append(command)
        if command in ("prepare", "prepare_single"):
            assert kw["target"] == self.terms["target"]
            return Screen("ready", self.terms | self.wallet | dict(checked=False))
        if command in ("start", "start_single"):
            self.wallet["energy"] -= self.terms["price"]
            if self.issue == "free":
                self.wallet["energy"] += self.terms["price"]
            if self.issue in ("natural", "drop", "debit"):
                self.wallet["energy"] += {"natural": 1, "drop": 5, "debit": -1}[self.issue]
            if command == "start_single":
                if self.terms["target"] == "Fire" and self.issue != "luck":
                    self.wallet["luck"] = max(0, self.wallet["luck"] - self.terms["price"])
                data = self.terms | self.wallet | dict(won=self.issue != "lost", done=1)
                if self.issue == "other":
                    data["floor"] = "replaced"
                return Screen("single_result", data)
            return Screen("running", self.terms | self.wallet | dict(done=1, sold=False, progress=1))
        if command == "close_single":
            self.cleared = True
        assert command in ("minimize", "leave", "leave_single", "close_single", "close_result")
        return Screen("idle", {})


def prepare(tmp_path, *, story=6, essence=0, issue="", energy=156, reserve=0, clock=None):
    store = StateStore(tmp_path, "profile")
    ledger = store.save(
        Ledger(0, None, None, 12, foreground={"WorldBoss": reserve}, daily=daily(NOW, story, essence))
    )
    selected = plan(ledger)
    port = Port(selected.target, energy=energy, issue=issue, size=selected.size)
    runner = Commission(port, store, POLICY, SPEC.battle.catalog, clock=clock)
    return store, runner, selected, port


@pytest.mark.parametrize(
    "issue",
    [
        "absent",
        "midnight",
        "future",
        "past",
        "incomplete",
        "extra",
        "paid",
        "tiers",
        "score",
        "wrong_count",
        "not_today",
        "luck",
    ],
)
def test_stale_or_malformed_does_not_open_any_stage(issue):
    snapshot = daily(NOW)
    if issue == "absent":
        snapshot = None
    elif issue == "midnight":
        snapshot = replace(snapshot, expires_at=snapshot.expires_at + 1)
    elif issue == "future":
        snapshot = replace(snapshot, observed_at=snapshot.observed_at + 1)
    elif issue == "past":
        snapshot = replace(snapshot, observed_at=snapshot.observed_at - 86400)
    elif issue == "incomplete":
        snapshot.rows.pop("friends")
    elif issue == "extra":
        snapshot.rows["unknown"] = snapshot.rows.pop("friends")
    elif issue == "paid":
        snapshot.rows["story"] = MissionRow(6, 10, True)
    elif issue == "tiers":
        snapshot.rewards["30"] = snapshot.rewards.pop("20")
    elif issue == "score":
        snapshot.rewards["60"] = True
    elif issue == "wrong_count":
        snapshot.rows["essence"] = MissionRow(0, 11, False, "Fire")
    elif issue == "not_today":
        snapshot = replace(snapshot, day="2026-09-17")
    elif issue == "luck":
        snapshot.rows["luck_one"] = MissionRow(4, 250, False)
    assert plan(Ledger(0, None, None, 0, daily=snapshot)) is None


def test_deficit_uses_only_the_selected_pool_and_target():
    ledger = Ledger(0, None, None, 0, daily=daily(NOW))
    assert plan(ledger).target == "Fire" and plan(ledger).size == 10
    assert plan(ledger, order=("story", "essence")).size == 1
    assert plan(ledger, order=()) is None
    assert plan(ledger, NOW + timedelta(days=1)) is None
    assert plan(replace(ledger, daily=daily(NOW, 10, 10))) is None
    for order, story in [
        (("story",), "Unset"),
        (("story",), "Fire"),
        (("essence", "essence"), "Unset"),
        (("other",), "Unset"),
    ]:
        with pytest.raises(Takeover):
            plan(ledger, order=order, story=story)
    ledger.daily.rows["essence"] = MissionRow(0, 10, False, "")
    with pytest.raises(Takeover):
        plan(ledger)


@pytest.mark.parametrize("other", ["FarmDimension", "FarmAmeriaLucky", "FarmEnergyDump"])
def test_shared_slot_never_opens_a_second_battle(other):
    batch = Batch("busy", "online", "running", task=other)
    assert plan(Ledger(0, batch, None, 0, daily=daily(NOW))) is None


def test_ten_wins_release_lane_and_restart_resumes_the_receipt(tmp_path):
    store, runner, selected, port = prepare(tmp_path)
    due = runner.visit(selected, NOW)
    running = store.read()
    assert due == NOW + timedelta(seconds=550)
    assert running.batch.mission_row == "essence" and running.protect_online
    assert port.actions == ["prepare", "start", "minimize"]
    port.scene, port.progress = "result", 10
    port.wallet.update(luck=0, energy=96)
    restarted = StateStore(tmp_path, "profile")
    runner = Commission(port, restarted, POLICY, SPEC.battle.catalog)
    runner.visit(plan(running, due, order=()), due)
    ledger = restarted.read()
    assert ledger.batch is None and not ledger.protect_online
    assert ledger.totals[TASK].wins == 10 and ledger.crystal_refill_spent == 12
    assert ledger.receipts[TASK]["essence"].values["credited"] == 10
    assert plan(ledger, due).loot == "story" and plan(ledger, due, order=("essence",)) is None
    assert port.actions[-1] == "close_result"


def test_partial_is_exact_and_rejected_as_ten(tmp_path):
    store, runner, selected, port = prepare(tmp_path, essence=10, story=8)
    assert selected.size == 1
    with pytest.raises(Takeover):
        decide(
            selected,
            Screen("ready", port.wallet | port.terms | dict(size=10, checked=False)),
            store.read(),
            POLICY,
            NOW,
        )
    later = runner.visit(selected, NOW)
    assert plan(store.read(), later).prior == 9
    with pytest.raises(Takeover, match="ExcessDailyRuns"):
        runner.visit(selected, later)
    later = runner.visit(plan(store.read(), later), later)
    assert plan(store.read(), later) is None
    assert port.actions == ["prepare_single", "start_single", "close_single", "leave"] * 2
    assert store.read().totals[TASK].wins == 2
    assert not store.read().batch


@pytest.mark.parametrize("issue", ["lost", "other", "free", "old", "luck", "debit"])
def test_single_failure_never_replays_or_credits(tmp_path, issue):
    store, runner, selected, port = prepare(tmp_path, essence=9, issue=issue)
    with pytest.raises(Takeover):
        runner.visit(selected, NOW)
    locked = store.read()
    assert locked.batch.mode == "single" and not locked.receipts
    with pytest.raises(Takeover, match="UnconfirmedTicket"):
        runner.visit(selected, NOW + timedelta(minutes=1))
    assert port.actions.count("start_single") == 1


@pytest.mark.parametrize("essence", [9, 10])
@pytest.mark.parametrize("issue", ["natural", "drop"])
def test_single_victory_with_wave_drop_even_over_cap(tmp_path, essence, issue):
    store, runner, selected, port = prepare(tmp_path, essence=essence, story=9, issue=issue)
    runner.visit(selected, NOW)
    assert selected.loot == ("story" if essence == 10 else "essence")
    assert not store.read().batch and store.read().totals[TASK].energy == 6
    assert store.read().receipts[TASK][selected.loot].values["credited"] == 10
    assert port.actions.count("start_single") == 1


def test_repeat_with_maximum_drops_exceeding_low_entry_price(tmp_path):
    store, runner, selected, port = prepare(tmp_path, story=0, essence=10)
    port.terms["price"] = 4
    due = runner.visit(selected, NOW)
    port.scene, port.progress = "result", 10
    port.wallet["energy"] = 166
    runner.visit(plan(store.read(), due), due)
    assert not store.read().batch and store.read().totals[TASK].energy == 40


def test_natural_energy_tick_below_cap(tmp_path):
    store, runner, selected, _ = prepare(tmp_path, essence=9, energy=60, issue="natural")
    due = runner.visit(selected, NOW)
    assert plan(store.read(), due).loot == "story"


def test_old_battle_and_orphan_result_are_never_claimed(tmp_path):
    store, runner, selected, port = prepare(tmp_path)
    for kind in ("running", "result", "full"):
        port.scene = kind
        with pytest.raises(Takeover):
            runner.visit(selected, NOW)
        assert not port.actions and not store.read().receipts


def test_foreground_reserve_no_implicit_topup(tmp_path):
    store, runner, selected, port = prepare(tmp_path, reserve=30, energy=89)
    runner.visit(selected, NOW)
    assert port.actions == ["prepare", "leave"] and not store.read().batch


def test_cross_reset_result_drops_snapshot_without_stealing_tomorrows_runs(tmp_path):
    store, runner, selected, port = prepare(tmp_path)
    runner.visit(selected, NOW)
    later = NOW + timedelta(days=1)
    port.scene, port.progress = "result", 10
    port.wallet.update(luck=500, energy=96)
    runner.visit(plan(store.read(), later), later)
    assert store.read().batch is None and store.read().daily is None
    assert not store.read().receipts


@pytest.mark.parametrize("failed_rescan", [False, True])
def test_prior_day_result_retains_interleaved_new_day_lower_bound(tmp_path, failed_rescan):
    from sw_core.mission import Options, visit
    from tests.test_mission import context

    start = NOW.replace(hour=23, minute=58)
    store = StateStore(tmp_path, "midnight")
    ledger = store.save(Ledger(0, None, None, 0, daily=daily(start)))
    port = Port("Fire")
    runner = Commission(port, store, POLICY, SPEC.battle.catalog)
    runner.visit(plan(ledger, start), start)
    first = context(store=store, now=start + timedelta(minutes=3))
    first.panel.progress.update(story=9, summon=3)
    visit(first, Options())
    observed = store.read().daily
    if failed_rescan:
        second = context(store=store, now=start + timedelta(minutes=4), issue="guild")
        with pytest.raises(Takeover):
            visit(second, Options())
        assert store.read().daily is None and store.read().daily_floor == observed
    finish = start + timedelta(minutes=10)
    port.scene, port.progress = "result", 10
    port.wallet.update(luck=500, energy=96)
    runner.visit(plan(store.read(), finish), finish)
    settled = store.read()
    assert not settled.batch and not settled.daily and settled.daily_floor == observed
    late = finish + timedelta(seconds=45)
    fresh = context(store=StateStore(tmp_path, "midnight"), now=late)
    fresh.panel.progress.update(story=0, summon=0)
    with pytest.raises(Takeover, match="MissionRegressed"):
        visit(fresh, Options(summon_unknown=True))
    assert "draw" not in fresh.panel.log and plan(store.read(), late, order=("story",)) is None
    assert store.read().daily_floor == observed


def test_clock_rolls_during_preparation(tmp_path):
    store, runner, selected, port = prepare(tmp_path, clock=lambda: NOW + timedelta(days=1))
    with pytest.raises(Takeover):
        runner.visit(selected, NOW)
    assert "start" not in port.actions and not store.read().batch


@pytest.mark.parametrize("initial", [0, 9])
@pytest.mark.parametrize("change", ["reset", "deadline", "revision"])
def test_final_admission_rechecks_after_vision(tmp_path, initial, change):
    store, runner, selected, port = prepare(tmp_path, essence=initial)
    original = port.act
    time = NOW
    runner.clock = lambda: time

    def during_recognition(command, source, **params):
        nonlocal time
        if command in ("start_single", "start"):
            if change == "revision":
                store.save(replace(store.read(), bag_lock="interrupted"))
            else:
                time += timedelta(days=1) if change == "reset" else timedelta(minutes=1)
            params["admit"]()
        return original(command, source, **params)

    port.act = during_recognition
    with pytest.raises(Takeover, match="ReinspectBeforeCommit|StaleVisit"):
        runner.visit(configure(selected, deadline="08:13"), NOW)
    assert store.read().batch.status == "starting" and not {"start_single", "start"} & set(port.actions)


@pytest.mark.parametrize("initial", [0, 9])
def test_essence_must_prove_luck_even_on_a_single(tmp_path, initial):
    store, runner, selected, port = prepare(tmp_path, essence=initial)
    del port.wallet["luck"]
    with pytest.raises(Takeover):
        runner.visit(selected, NOW)
    assert not store.read().batch and not {"start_single", "start"} & set(port.actions)


@pytest.mark.parametrize(
    "issue", ["future", "prior_day", "wrong_kind", "wrong_pool", "unknown", "capacity", "missing_luck"]
)
def test_reject_mismatched_resumed_gap_ticket(tmp_path, issue):
    store, runner, selected, port = prepare(tmp_path)
    due = runner.visit(selected, NOW)
    running = store.read()
    batch = running.batch
    changed = {
        "future": dict(snapshot_at=batch.started + 1),
        "prior_day": dict(snapshot_at=batch.started - 86400),
        "wrong_kind": dict(loot="story", mission_row="story"),
        "wrong_pool": dict(pool="dimension"),
        "unknown": dict(target="Other"),
        "capacity": dict(pre_capacity=103),
        "missing_luck": dict(pre_luck=None),
    }[issue]
    saved = store.save(replace(running, batch=replace(batch, **changed)))
    port.scene, port.progress = "result", 10
    port.wallet.update(luck=0, energy=96)
    with pytest.raises(Takeover):
        runner.visit(plan(saved, due), due)
    if issue == "capacity":
        saved = replace(saved, revision=saved.revision + 1, batch=replace(saved.batch, minimized=False))
    assert store.read() == saved and "close_result" not in port.actions


@pytest.mark.parametrize(
    "issue", ["missing", "capacity", "guessed_free", "unexplained_debit", "past_paid_floor"]
)
def test_unexplained_result_balance_is_never_credited(tmp_path, issue):
    store, runner, selected, port = prepare(tmp_path)
    due = runner.visit(selected, NOW)
    port.scene, port.progress = "result", 10
    port.wallet.update(energy=96, luck=0)
    if issue == "missing":
        del port.wallet["energy"]
    if issue == "capacity":
        port.wallet["capacity"] = 160
    if issue == "guessed_free":
        port.wallet["energy"] = 156
    if issue == "unexplained_debit":
        port.wallet["energy"] = 1
    if issue == "past_paid_floor":
        port.progress = 8
        port.wallet["energy"] = 108
        port.terms["reason"] = "full"
        store.save(replace(store.read(), paid_floor=9))
    state = store.read()
    with pytest.raises(Takeover):
        runner.visit(plan(state, due), due)
    assert (
        store.read()
        == replace(state, revision=state.revision + 1, batch=replace(state.batch, minimized=False))
        and "close_result" not in port.actions
    )


def test_foreground_energy_is_separate_and_cleared_with_the_ticket(tmp_path):
    store, runner, selected, port = prepare(tmp_path)
    due = runner.visit(selected, NOW)
    port.scene, port.progress = "result", 10
    port.wallet.update(energy=81, luck=0)
    state = store.save(replace(store.read(), paid_floor=6, front_spent=15))
    runner.visit(plan(state, due), due)
    assert store.read().receipts[TASK]["essence"].values["credited"] == 10
    assert store.read().front_spent == 0 and store.read().paid_floor == 0
    assert not store.read().possible_credit and store.read().batch is None


@pytest.mark.parametrize(
    "live,ok",
    [
        (((1222, 250, 95, 60), 3), True),
        (((1222, 250, 95, 60), 4), False),
        (((1222, 381, 95, 60), 3), False),
        (((1242, 249, 97, 61), 3), False),
    ],
)
def test_same_quote_bounds_ocr_jitter_without_accepting_another_row(live, ok):
    from sw_core.gap import same_quote

    assert same_quote(((1222, 249, 97, 61), 3), live) is ok


def test_revision_change_during_single_loot_stops_before_return(tmp_path):
    store, runner, selected, port = prepare(tmp_path, essence=9)
    original = port.act

    def during_close(command, source, **params):
        if command == "close_single":
            assert params["admit"]()
            store.save(store.read())
            params["admit"]()
            pytest.fail("stale reward confirmation")
        return original(command, source, **params)

    port.act = during_close
    with pytest.raises(Takeover, match="StaleReceipt"):
        runner.visit(selected, NOW)
    assert store.read().batch.status == "settling" and "close_single" not in port.actions
