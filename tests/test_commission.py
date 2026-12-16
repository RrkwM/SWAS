"""Replay independent visits with a real, per-profile state file and a strict semantic UI."""

import subprocess
import sys
from collections import deque
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from msgspec.structs import replace as update

from sw_core.commission import Commission
from sw_core.contracts import Policy, Screen, Takeover
from sw_core.planning import Plan
from sw_core.state import Batch, StateStore, Totals

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone(timedelta(hours=8)))
PLAN = Plan("CustomTask", "first", "lucky", size=30)
POLICY = Policy(20, False, False, 0, False, False, False)
IDLE = Screen("idle", {})
COMMON = dict(target=PLAN.target, floor="final", size=30, pool="normal")


def ready(**changes):
    fields = dict(
        **COMMON, price=9, checked=True, cleared=True, highest=True, luck=440, energy=400, capacity=350
    )
    return Screen("ready", fields | changes)


def active(**changes):
    return Screen("running", dict(**COMMON, done=1, energy=391, luck=440) | changes)


def result(**changes):
    return Screen("result", dict(**COMMON, done=30, progress=30, failed=1, sold=False, luck=179) | changes)


class Script:
    def __init__(self, root, frame, *steps, policy=POLICY):
        self.store = StateStore(root, "player")
        self.frame = frame
        self.steps = deque(steps)
        self.inputs = []
        self.reads = 0
        self.runner = Commission(self, self.store, policy, {})

    def read(self):
        self.reads += 1
        return self.frame

    peek = read

    def act(self, command, source, **params):
        assert source == self.frame
        self.inputs.append(command)
        expected, output = self.steps.popleft()
        assert command == expected
        if command == "start":
            ticket = self.store.read().batch
            assert ticket.status == "starting" and ticket.ticket
            assert ticket.pre_energy == source.number("energy")
            assert ticket.pre_capacity == source.number("capacity")
            assert ticket.pre_luck == source.fields.get("luck")
        if command == "minimize":
            ticket = self.store.read().batch
            assert ticket.status == "running" and ticket.due > ticket.started
            assert not ticket.minimized
        if command == "select_preset" and source.kind == "result":
            state = self.store.read()
            assert state.batch.status == "settling" and state.batch.wins == 29 and state.pending
        if command == "prepare":
            assert params == {"target": PLAN.target}
        self.frame = output
        return self.frame

    def visit(self, plan=PLAN, now=NOW):
        when = self.runner.visit(plan, now)
        assert when > now and when.tzinfo == now.tzinfo
        assert not self.steps
        return when


def launch(root, size=30, luck=440):
    run = Script(
        root,
        ready(size=size, checked=size == 30, luck=luck),
        ("start", active(size=size, luck=luck)),
        ("minimize", IDLE),
    )
    assert run.visit(replace(PLAN, size=size)) == NOW + timedelta(seconds=PLAN.seconds)
    return run.store.read()


@pytest.mark.parametrize("frame", [active(), result(), Screen("selection", {}), Screen("unknown", {})])
def test_unowned_startup_never_enters_or_sells(tmp_path, frame):
    port = Script(tmp_path, frame, policy=replace(POLICY, sell_own_batch=True))
    with pytest.raises(Takeover):
        port.visit()
    assert port.reads == 1 and not port.inputs and port.store.read().revision == 0


@pytest.mark.parametrize("size", [10, 30])
def test_minimize_resume_and_counter_is_not_a_receipt(tmp_path, size):
    plan = replace(PLAN, size=size)
    run = Script(
        tmp_path,
        Screen("panel", {}),
        ("prepare", ready(size=10 if size == 30 else 30, checked=size != 30)),
        ("toggle", ready(size=size, checked=size == 30)),
        ("start", active(size=size, moon=True, seconds=23)),
        ("minimize", IDLE),
    )
    due = run.visit(plan)
    assert due == NOW + timedelta(seconds=23 * size)
    first = run.store.read().batch
    assert (
        first.ticket
        and first.observed_at == int(NOW.timestamp())
        and first.progress == 1
        and first.due == int(due.timestamp())
    )
    waiting = Script(tmp_path, active(size=size, done=size), ("minimize", IDLE))
    later = waiting.visit(plan, due)
    assert later == due + timedelta(seconds=23 * size // (size - 1))
    data = waiting.store.read()
    assert not data.totals and data.batch.progress == size and data.batch.ticket == first.ticket
    assert data.batch.status == "running" and data.batch.wins is None


@pytest.mark.parametrize(
    "screen",
    [
        result(),
        active(energy=None),
        active(energy=390),
        active(energy=392),
        active(sold=True),
        active(done=15),
        active(target="other"),
        active(floor="elsewhere"),
        active(size=10),
        active(pool="dimension"),
        active(luck=431),
        active(price=7),
        Screen("full", {"inventory": "other"}),
    ],
)
def test_start_lacks_confirmation_blocks_restart(tmp_path, screen):
    run = Script(tmp_path, ready(), ("start", screen))
    with pytest.raises(Takeover):
        run.visit()
    state = run.store.read()
    assert state.batch.status == "starting" and not state.batch.observed_at and not state.totals
    after = Script(tmp_path, result(), policy=replace(POLICY, sell_own_batch=True))
    with pytest.raises(Takeover):
        after.visit()
    assert after.reads == 1 and not after.inputs and after.store.read() == state


@pytest.mark.parametrize(
    "switched", [ready(size=10, checked=False), ready(checked=False), ready(price=8), ready(floor="other")]
)
def test_toggle_quote_is_not_reused(tmp_path, switched):
    run = Script(tmp_path, ready(size=10, checked=False), ("toggle", switched))
    with pytest.raises(Takeover):
        run.visit()
    assert run.inputs == ["toggle"] and not run.store.read().batch


def test_minimize_must_be_confirmed_without_intermediate_input(tmp_path):
    blocked = Script(tmp_path / "next", ready(), ("start", active()), ("minimize", active()))
    with pytest.raises(Takeover, match="UnconfirmedExit"):
        blocked.visit()
    assert blocked.store.read().protect_online
    assert not blocked.store.read().batch.minimized


@pytest.mark.parametrize("already_running", [False, True])
def test_interrupted_handoff_preserves_owner_but_blocks_foreground_until_success(tmp_path, already_running):
    from tests.test_mission import context

    if already_running:
        assert launch(tmp_path).batch.minimized
        blocked = Script(tmp_path, active(), ("minimize", active()))
    else:
        blocked = Script(tmp_path, ready(), ("start", active()), ("minimize", active()))
    with pytest.raises(Takeover, match="UnconfirmedExit"):
        blocked.visit(now=NOW + timedelta(seconds=30))
    failed = blocked.store.read()
    assert not failed.batch.minimized and failed.protect_online
    with pytest.raises(Takeover, match="BusyLane"):
        context(store=blocked.store, now=NOW + timedelta(minutes=1))
    resumed = Script(tmp_path, active(), ("minimize", IDLE))
    resumed.visit(now=NOW + timedelta(seconds=60))
    assert resumed.inputs == ["minimize"]
    assert (
        context(store=resumed.store, now=NOW + timedelta(minutes=1)).ledger.batch.ticket
        == failed.batch.ticket
    )


@pytest.mark.parametrize(
    "screen",
    [
        active(pool="dimension"),
        active(sold=True),
        active(luck=441),
        active(luck=432),
        active(done=0),
        active(done=31),
        active(floor="other"),
        active(size=10),
        result(sold=True),
        result(luck=None),
        result(pool="dimension"),
        result(target="other"),
        result(done=29),
        result(progress=29),
        result(failed=31),
        result(failed=True),
        result(failed=-1),
        result(done=15, progress=15),
        result(luck=0),
        result(done=15, progress=15, failed=0, reason="defeat"),
        Screen("full", {"inventory": "rune"}),
        ready(),
    ],
)
def test_untrusted_resume_only_revokes_handoff_without_inputs(tmp_path, screen):
    state = launch(tmp_path)
    resumed = Script(tmp_path, screen, policy=replace(POLICY, sell_own_batch=True, clear_on_full=True))
    with pytest.raises(Takeover):
        resumed.visit(now=NOW + timedelta(minutes=30))
    assert not resumed.inputs and resumed.store.read() == update(
        state, revision=state.revision + 1, batch=update(state.batch, minimized=False)
    )


@pytest.mark.parametrize(
    ("done", "failed", "reason", "luck"),
    [(15, 0, "full", 440), (15, 2, "defeat", 440), (30, 1, "complete", 1), (30, 30, "complete", 100)],
)
def test_partial_results_and_luck_are_exactly_once(tmp_path, done, failed, reason, luck):
    initial = launch(tmp_path, luck=luck)
    frame = result(
        done=done, progress=done, failed=failed, reason=reason, luck=max(0, luck - (done - failed) * 9)
    )
    finish = Script(tmp_path, frame, ("close_result", IDLE))
    finish.visit(now=NOW + timedelta(minutes=30))
    state = finish.store.read()
    assert not state.batch and state.last_ticket == initial.batch.ticket
    assert state.last_luck == max(0, luck - (done - failed) * 9)
    assert state.totals == {PLAN.task: Totals(1, done - failed, done * 9)}
    again = Script(tmp_path, frame)
    with pytest.raises(Takeover):
        again.visit()
    assert not again.inputs and again.store.read() == state
    saved = again.store.save(update(state, batch=initial.batch))
    duplicate = Script(tmp_path, frame, policy=replace(POLICY, sell_own_batch=True))
    with pytest.raises(Takeover, match="UnconfirmedTicket"):
        duplicate.visit(now=NOW + timedelta(minutes=31))
    assert not duplicate.inputs and duplicate.store.read() == saved


def test_verified_sale_interrupted_close_cannot_repeat(tmp_path):
    launch(tmp_path)
    policy = replace(POLICY, sell_own_batch=True)
    sold = result(sold=True)
    run = Script(
        tmp_path,
        result(),
        ("select_preset", Screen("selection", dict(scope="result", preset=True, count=2))),
        ("quote_sale", Screen("sale_confirm", dict(scope="result", count=2, mana=500))),
        ("confirm_sale", sold),
        ("close_result", sold),
        policy=policy,
    )
    with pytest.raises(Takeover, match="UnconfirmedExit"):
        run.visit(now=NOW + timedelta(minutes=30))
    snapshot = run.store.read()
    assert snapshot.batch.status == "settling" and snapshot.batch.sale_done and not snapshot.totals
    resumed = Script(tmp_path, sold, policy=policy)
    with pytest.raises(Takeover):
        resumed.visit()
    assert not resumed.inputs and resumed.store.read() == snapshot


def test_cross_day_uses_fresh_luck_and_preserves_spending(tmp_path):
    initial = launch(tmp_path)
    noon = NOW + timedelta(days=1)
    new = Script(tmp_path, result(luck=487), ("close_result", IDLE))
    new.store.save(update(initial, crystal_refill_spent=150, friend_spent=500))
    new.visit(now=noon)
    data = new.store.read()
    assert (data.day, data.last_luck, data.friend_spent, data.crystal_refill_spent) == (
        "2026-12-17",
        487,
        500,
        150,
    )
    assert data.totals[PLAN.task] == Totals(1, 29, 270)
    stop = Script(tmp_path, ready())
    assert stop.visit(replace(PLAN, stop="rounds", limit=1), noon).hour == 0
    assert not stop.reads and not stop.inputs


def test_reconcile_from_another_python_process(tmp_path):
    # The writer exits before a new runtime opens the file.
    code = "import sys; from pathlib import Path; from tests.test_commission import launch; launch(Path(sys.argv[1]))"
    subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path)], check=True, timeout=30)
    port = Script(tmp_path, result(), ("close_result", IDLE))
    port.visit(now=NOW + timedelta(hours=1))
    assert port.store.read().totals[PLAN.task] == Totals(1, 29, 270)


def test_stale_task_cannot_navigate_through_an_inventory_lock(tmp_path, monkeypatch):
    port = Script(tmp_path, Screen("panel", {}))

    def stale():
        port.store.save(update(port.store.read(), bag_lock="other"))
        return port.frame

    monkeypatch.setattr(port, "read", stale)
    with pytest.raises(Takeover, match="StaleVisit"):
        port.visit()
    assert not port.inputs and port.store.read().bag_lock == "other"


def test_naive_datetime_refused_before_start(tmp_path):
    port = Script(tmp_path, ready())
    with pytest.raises(Takeover, match="MissingTimezone"):
        port.visit(now=NOW.replace(tzinfo=None))
    assert not port.reads and not port.inputs


def test_unrelated_lane_and_inventory_lock(tmp_path):
    data = launch(tmp_path)
    other = Script(tmp_path, ready())
    plan = Plan("OtherTask", "second", "dimension", pool="dimension")
    assert other.visit(plan).timestamp() == data.batch.due
    saved = other.store.save(update(data, batch=Batch("scout", "scout", "running")))
    other.visit()
    other.store.save(update(saved, batch=None, bag_lock="reserved"))
    with pytest.raises(Takeover, match="PendingConfirmation"):
        other.visit()
    assert not other.inputs and not other.reads


def test_gated_refill_yields_before_start(tmp_path):
    offer = Screen(
        "refill_offer", dict(product="energy", currency="Mail", quantity=1, energy=20, cost=0, gain=300)
    )
    run = Script(
        tmp_path,
        ready(energy=20),
        ("find_refill", offer),
        ("claim_mail", ready(energy=320)),
        ("leave", IDLE),
        policy=replace(POLICY, refill=True),
    )
    run.visit()
    assert run.reads == 2 and not run.store.read().batch
    blocked = Script(tmp_path, ready(energy=300), ("leave", IDLE), policy=replace(POLICY, reserve=31))
    blocked.visit()
    assert blocked.inputs == ["leave"]


def test_clear_after_confirmed_start_interception(tmp_path):
    run = Script(
        tmp_path,
        ready(),
        ("start", Screen("full", dict(inventory="rune"))),
        ("open_bag", Screen("bag", dict(count=50, display_total=50))),
        ("select_preset", Screen("selection", dict(scope="bag", preset=True, count=11))),
        ("quote_sale", Screen("sale_confirm", dict(scope="bag", count=11, mana=200))),
        ("confirm_sale", Screen("bag", dict(count=39, display_total=39))),
        ("leave", IDLE),
        policy=replace(POLICY, clear_on_full=True),
    )
    run.visit()
    state = run.store.read()
    assert not state.batch and not state.pending and not state.bag_lock and not state.totals


def test_midnight_during_navigation_blocks_new_start(tmp_path):
    run = Script(tmp_path, ready())
    run.runner.clock = lambda: NOW + timedelta(days=1)
    with pytest.raises(Takeover, match="Reinspect"):
        run.visit()
    assert not run.inputs and run.store.read().batch is None


@pytest.mark.parametrize("expired", [True, False])
def test_last_funded_batch_or_payment_deadline(tmp_path, expired):
    detail = dict(
        product="energy",
        currency="Crystal",
        tier="IV",
        quantity=1,
        remaining=2,
        energy=0,
        balance=150,
        cost=150,
        gain=500,
    )
    run = Script(
        tmp_path,
        ready(energy=0),
        ("find_refill", Screen("refill_offer", detail)),
        ("quote_refill", Screen("refill_confirm", detail)),
        ("pay_refill", ready(energy=500, balance=0)),
        ("start", active(energy=491)),
        ("minimize", IDLE),
        policy=replace(
            POLICY, refill=True, refill_order=("Crystal",), crystal_refill=True, crystal_budget=150
        ),
    )
    run.runner.services.catalog = {"Crystal": {"IV": {"cost": 150, "gain": 500}}}
    plan = replace(PLAN, stop="budget", deadline="12:01")
    if expired:
        run.runner.clock = iter([NOW, NOW + timedelta(minutes=1)]).__next__
        with pytest.raises(Takeover, match="Reinspect"):
            run.visit(plan)
        assert run.inputs == ["find_refill", "quote_refill"] and run.store.read().pending
    else:
        run.visit(plan)
        data = run.store.read()
        assert data.crystal_refill_spent == 150 and data.batch.status == "running"


def test_no_unowned_bag_or_passed_deadline(tmp_path):
    run = Script(tmp_path, Screen("full", dict(inventory="rune")), policy=replace(POLICY, clear_on_full=True))
    run.visit(replace(PLAN, stop="rounds", limit=0))
    assert not run.reads and not run.inputs
    with pytest.raises(Takeover, match="UnownedInterception"):
        run.visit()
    assert not run.inputs


def test_full_with_conflicting_start_is_unsafe(tmp_path):
    run = Script(
        tmp_path,
        ready(),
        ("start", Screen("full", dict(inventory="rune", started=True))),
        policy=replace(POLICY, clear_on_full=True),
    )
    with pytest.raises(Takeover):
        run.visit()
    assert run.store.read().batch.status == "starting" and run.inputs == ["start"]


@pytest.mark.parametrize("stop,limit", [("rounds", 1), ("energy", 270)])
def test_daily_limit_reopens_at_local_midnight_without_resetting_spending(tmp_path, stop, limit):
    run = Script(tmp_path, ready(), ("start", active()), ("minimize", IDLE))
    yesterday = run.store.save(
        update(
            run.store.read(),
            day=NOW.date().isoformat(),
            last_luck=0,
            totals={PLAN.task: Totals(1, 30, 270), "another": Totals(2, 1, 65)},
            foreground={"reserve": 5},
            friend_spent=500,
            crystal_refill_spent=150,
        )
    )
    plan = replace(PLAN, stop=stop, limit=limit)
    midnight = NOW + timedelta(hours=12)
    paused = Script(tmp_path, ready())
    assert paused.visit(plan) == midnight
    assert not paused.reads and paused.store.read() == yesterday
    run.visit(plan, midnight)
    today = run.store.read()
    assert today.day == midnight.date().isoformat() and not today.totals
    assert today.batch.status == "running" and today.last_luck == 440
    assert (today.friend_spent, today.crystal_refill_spent, today.foreground) == (500, 150, {"reserve": 5})


def test_budget_not_reopened_by_new_day(tmp_path):
    run = Script(tmp_path, ready(), policy=replace(POLICY, refill=True, crystal_budget=150))
    run.store.save(
        update(
            run.store.read(),
            day=NOW.date().isoformat(),
            totals={PLAN.task: Totals(1, 30, 270)},
            crystal_refill_spent=150,
        )
    )
    run.visit(replace(PLAN, stop="budget"), NOW + timedelta(days=1))
    assert not run.reads and not run.inputs
    state = run.store.read()
    assert not state.totals and state.crystal_refill_spent == 150


@pytest.mark.parametrize(
    "before,delta,ok",
    [
        (300, 0, True),
        (300, 1, True),
        (300, 2, False),
        (300, -1, False),
        (350, 0, True),
        (350, 1, False),
        (400, 0, True),
        (400, 1, False),
    ],
)
def test_start_debit_allows_at_most_one_recovery_tick_below_capacity(tmp_path, before, delta, ok):
    run = Script(
        tmp_path, ready(energy=before), ("start", active(energy=before - 9 + delta)), ("minimize", IDLE)
    )
    if ok:
        run.visit()
        assert run.inputs == ["start", "minimize"]
    else:
        with pytest.raises(Takeover, match="UnverifiedEnergy"):
            run.visit()
        assert run.inputs == ["start"]
    batch = run.store.read().batch
    assert batch.status == ("running" if ok else "starting")
    assert (batch.pre_energy, batch.pre_luck, batch.pre_capacity) == (before, 440, 350)


def test_resume_requires_monotonic_time_progress_and_luck(tmp_path):
    launch(tmp_path)
    later = NOW + timedelta(minutes=8)
    run = Script(tmp_path, active(done=9, luck=377), ("minimize", IDLE))
    run.visit(now=later)
    snapshot = run.store.read()
    assert snapshot.batch.observed_at == int(later.timestamp())
    for when, frame in (
        (later - timedelta(seconds=1), result()),
        (later, active(done=8, luck=377)),
        (later, active(done=9, luck=386)),
        (later, active(done=10, luck=375)),
        (later, active(done=10, luck=359)),
        (later, active(done=10, luck=350)),
        (later, result(done=15, progress=15, failed=10, reason="full", luck=395)),
    ):
        check = Script(tmp_path, frame, policy=replace(POLICY, sell_own_batch=True))
        with pytest.raises(Takeover):
            check.visit(now=when)
        if when >= later and snapshot.batch.minimized:
            snapshot = update(
                snapshot, revision=snapshot.revision + 1, batch=update(snapshot.batch, minimized=False)
            )
        assert not check.inputs and check.store.read() == snapshot


def test_deadline_blocks_new_work_but_not_existing_receipt(tmp_path):
    run = Script(tmp_path, ready())
    plan = replace(PLAN, deadline="12:00")
    assert run.visit(plan) == NOW + timedelta(hours=12)
    assert not run.reads
    launch(tmp_path)
    finish = Script(tmp_path, result(), ("close_result", IDLE))
    finish.visit(plan, NOW + timedelta(hours=1))
    assert not finish.store.read().batch and finish.store.read().totals[PLAN.task].wins == 29


def test_dimension_needs_no_luck_read_and_uses_its_own_ticket(tmp_path):
    plan = replace(PLAN, mode="dimension", pool="dimension")
    prepare = ready(pool=plan.pool)
    running = active(pool=plan.pool)
    summary = result(pool=plan.pool)
    for frame in prepare, running, summary:
        del frame.fields["luck"]
    run = Script(tmp_path, prepare, ("start", running), ("minimize", IDLE))
    run.visit(plan)
    assert run.store.read().batch.pre_luck is None
    Script(tmp_path, summary, ("close_result", IDLE)).visit(plan, NOW + timedelta(minutes=20))
    assert run.store.read().totals[PLAN.task].wins == 29


def test_cross_day_first_sample_rebases_then_verifies_live_deltas(tmp_path):
    launch(tmp_path)
    now = NOW + timedelta(days=1)
    sample = Script(tmp_path, active(done=10, luck=480), ("minimize", IDLE))
    sample.visit(now=now)
    assert sample.store.read().last_luck == 480
    changed = Script(tmp_path, active(done=11, luck=462))
    with pytest.raises(Takeover, match="UnverifiedLuck"):
        changed.visit(now=now + timedelta(minutes=1))
    assert not changed.inputs
    Script(tmp_path, active(done=11, luck=471), ("minimize", IDLE)).visit(now=now + timedelta(minutes=1))


@pytest.mark.parametrize("mode", ["lucky", "dump"])
def test_normal_ticket_missing_basis_cannot_authorize_sale(tmp_path, mode):
    state = launch(tmp_path)
    run = Script(tmp_path, result(), policy=replace(POLICY, sell_own_batch=True))
    run.store.save(update(state, batch=update(state.batch, pre_luck=None)))
    with pytest.raises(Takeover, match="UnconfirmedTicket"):
        run.visit(replace(PLAN, mode=mode), now=NOW + timedelta(minutes=30))
    assert not run.inputs


@pytest.mark.parametrize("energy", [10, 400])
def test_dump_missing_luck_refuses_refill_and_start(tmp_path, energy):
    quote = ready(energy=energy)
    del quote.fields["luck"]
    port = Script(tmp_path, quote, policy=replace(POLICY, refill=True))
    with pytest.raises(Takeover, match="InvalidNumber"):
        port.visit(replace(PLAN, mode="dump", stop="rounds", limit=1))
    assert not port.inputs and not port.store.read().batch


@pytest.mark.parametrize("remaining", [0, 1, None])
def test_dump_enforces_depleted_luck_on_settlement(tmp_path, remaining):
    plan = replace(PLAN, mode="dump")
    port = Script(tmp_path, ready(luck=0), ("start", active(luck=0)), ("minimize", IDLE))
    due = port.visit(plan)
    assert port.store.read().batch.pre_luck == 0
    receipt = result(luck=remaining)
    if remaining == 0:
        settle = Script(tmp_path, receipt, ("close_result", IDLE))
        settle.visit(plan, due)
        assert settle.store.read().last_luck == 0 and not settle.store.read().batch
        return
    if remaining is None:
        del receipt.fields["luck"]
    settle = Script(tmp_path, receipt, policy=replace(POLICY, sell_own_batch=True))
    with pytest.raises(Takeover, match="UnverifiedLuck|InvalidNumber"):
        settle.visit(plan, due)
    assert not settle.inputs and settle.store.read().batch.status == "running"


def test_depleted_luck_cannot_erase_previously_proven_defeats(tmp_path):
    launch(tmp_path, luck=9)
    Script(tmp_path, active(done=29, luck=9), ("minimize", IDLE)).visit(now=NOW + timedelta(minutes=20))
    Script(tmp_path, active(done=30, luck=0), ("minimize", IDLE)).visit(now=NOW + timedelta(minutes=21))
    run = Script(tmp_path, result(failed=0, luck=0), policy=replace(POLICY, sell_own_batch=True))
    with pytest.raises(Takeover, match="UnverifiedLuck"):
        run.visit(now=NOW + timedelta(minutes=22))
    assert not run.inputs and run.store.read().batch.status == "running"


def test_impossible_same_second_progress(tmp_path):
    launch(tmp_path)
    run = Script(tmp_path, result(), policy=replace(POLICY, sell_own_batch=True))
    with pytest.raises(Takeover, match="InvalidProgressTime"):
        run.visit()
    assert not run.inputs


@pytest.mark.parametrize("at", ["close", "confirm"])
def test_reconciled_receipt_cannot_authorize_any_input_after_revision_change(tmp_path, at):
    launch(tmp_path)
    port = Script(tmp_path, result())
    issued = []

    def close(command, source, **kw):
        assert command == "close_result" and source == result()
        ledger = port.store.read()
        assert ledger.batch.status == "settling" and ledger.batch.wins == 29
        assert ledger.batch.ticket and not ledger.batch.sale_done
        if at == "confirm":
            assert kw["admit"]()
            issued.append("close")
        port.store.save(ledger)
        kw["admit"]()
        pytest.fail("A stale receipt must not authorize an input")

    port.act = close
    with pytest.raises(Takeover, match="StaleReceipt"):
        port.visit(now=NOW + timedelta(hours=1))
    assert issued == (["close"] if at == "confirm" else [])
    assert port.store.read().batch.status == "settling"
    orphan = Script(tmp_path, Screen("keep", {}))
    with pytest.raises(Takeover):
        orphan.visit(now=NOW + timedelta(hours=1))
    assert not orphan.inputs and not orphan.store.read().totals


@pytest.mark.parametrize("duplicate", [True, False])
def test_foreign_save_between_settlement_and_close_cannot_mint_a_ticket(tmp_path, duplicate):
    launch(tmp_path)
    port = Script(tmp_path, result())
    original = port.runner.services.settle

    def stale(*a, **kw):
        screen, saved = original(*a, **kw)
        port.store.save(update(saved, last_ticket=saved.batch.ticket) if duplicate else saved)
        return screen, saved

    port.runner.services.settle = stale
    with pytest.raises(Takeover, match="StaleReceipt"):
        port.visit(now=NOW + timedelta(hours=1))
    assert not port.inputs and port.store.read().batch.status == "settling"


@pytest.mark.parametrize(("progress", "delay", "expected"), [(1, 60, 2), (6, 800, 20), (1, 7200, None)])
def test_learned_pace_uses_progress_or_prompt_result_and_survives_restart(
    tmp_path, progress, delay, expected
):
    launch(tmp_path)
    if progress > 1:
        Script(tmp_path, active(done=progress, luck=395), ("minimize", IDLE)).visit(
            now=NOW + timedelta(seconds=100)
        )
    finish = NOW + timedelta(seconds=delay)
    Script(tmp_path, result(), ("close_result", IDLE)).visit(now=finish)
    start = finish + timedelta(seconds=30)
    run = Script(tmp_path, ready(), ("start", active()), ("minimize", IDLE))
    assert run.visit(now=start) == start + timedelta(seconds=expected * 30 if expected else 60)
    state = run.store.read()
    for other in (update(state.batch, target="different"), update(state.batch, floor="other")):
        assert Commission._timing(state, other, start)[0] == 0


@pytest.mark.parametrize("size", [10, 30])
def test_fast_team_learns_using_only_returned_wake_times(tmp_path, size):
    plan = replace(PLAN, size=size)
    launch(tmp_path, size=size)
    first = Script(tmp_path, active(size=size, done=4, luck=413), ("minimize", IDLE))
    check = datetime.fromtimestamp(first.store.read().batch.due, NOW.tzinfo)
    due = first.visit(plan, now=check)
    assert due == NOW + timedelta(seconds=size * 20)
    summary = result(size=size, done=size, progress=size, luck=440 - 9 * (size - 1))
    Script(tmp_path, summary, ("close_result", IDLE)).visit(plan, now=due)
    fresh = Script(
        tmp_path, ready(size=size, checked=size == 30), ("start", active(size=size)), ("minimize", IDLE)
    )
    assert fresh.visit(plan, now=due) == due + timedelta(seconds=size * 20)
