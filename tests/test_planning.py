"""Pure decisions. Readings are fixtures, never captured account values."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from sw_core.contracts import Policy, Screen, Takeover
from sw_core.planning import Plan, decide
from sw_core.state import Batch, Ledger, Totals

NOW = datetime(2026, 12, 16, 13, 52, 30, tzinfo=timezone(timedelta(hours=8)))
PLAN = Plan("CustomTask", "selected", "lucky")
DUMP = replace(PLAN, task="OtherTask", mode="dump")
DIM = Plan("AnotherTask", "secondary", "dimension", pool="dimension", loot="awakening")
POLICY = Policy(20, False, False, 0, False, False, False)
EMPTY = Ledger(0, None, None, 0)
READY = dict(
    target=PLAN.target,
    pool="normal",
    floor="verified",
    highest=True,
    cleared=True,
    checked=False,
    size=10,
    energy=100,
    capacity=93,
    price=7,
    luck=70,
)


def choose(plan=PLAN, ledger=EMPTY, policy=POLICY, **fields):
    return decide(plan, Screen("ready", READY | fields), ledger, policy, NOW)


@pytest.mark.parametrize("key", list(READY))
def test_missing_is_not_zero_or_false(key):
    frame = Screen("ready", {k: v for k, v in READY.items() if k != key})
    with pytest.raises(Takeover):
        decide(PLAN, frame, EMPTY, POLICY, NOW)


@pytest.mark.parametrize(
    "invalid",
    [
        dict(task=" "),
        dict(mode="unknown"),
        dict(pool="dimension"),
        dict(target=" "),
        dict(loot="awakening"),
        dict(loot="unknown"),
        dict(stop="other"),
        dict(tail="auto"),
        dict(limit=-1),
        dict(seconds=0),
        dict(deadline=True),
        dict(size=10.0),
        dict(size=5),
    ],
)
def test_invalid_plan(invalid):
    with pytest.raises(Takeover):
        choose(replace(PLAN, **invalid))


@pytest.mark.parametrize(
    "invalid",
    [
        dict(lucky_eligible=False),
        dict(loot="artifact"),
        dict(target="other"),
        dict(pool="dimension"),
        dict(highest=False),
        dict(cleared=False),
        dict(highest=1),
        dict(floor=""),
        dict(floor=1),
        dict(capacity=0),
        dict(energy=-1),
        dict(energy=False),
        dict(price=0),
        dict(price=1.5),
        dict(luck=-1),
        dict(luck=None),
        dict(luck="0"),
        dict(size=30),
        dict(checked=True),
        dict(size=20),
        dict(checked=0),
    ],
)
def test_bad_quote_never_toggles_or_pays(invalid):
    with pytest.raises(Takeover):
        choose(policy=replace(POLICY, refill=True), **invalid)


def test_lucky_tail_and_exact_boundaries():
    strict = replace(PLAN, tail="strict_full_round")
    assert choose(luck=0) == choose(strict, luck=69) == "done"
    assert choose(luck=1) == choose(strict, luck=70) == "start"
    assert choose(strict, luck=70, price=8) == "done"
    assert choose(replace(strict, size=30), luck=70, energy=300) == "done"
    assert choose(energy=70) == "start"
    assert choose(energy=69) == "done"
    assert choose(energy=300, capacity=1, price=29) == "start"


def test_requested_size_not_chosen_by_affordability():
    large = replace(PLAN, size=30)
    assert choose(large, energy=200) == "done"
    assert choose(large, energy=210) == "toggle"
    assert choose(energy=70, checked=True, size=30) == "toggle"
    assert choose(large, energy=210, checked=True, size=30) == "start"
    refill = replace(POLICY, refill=True)
    assert choose(large, policy=refill) == "toggle"
    assert choose(large, policy=refill, checked=True, size=30) == "refill"
    assert choose(DUMP, energy=69, policy=refill) == "done"


def test_reservation_and_independent_pool():
    reserve = Ledger(1, None, None, 0, foreground={"boss": 30, "maze": 7})
    policy = replace(POLICY, reserve=5, refill=True)
    assert choose(PLAN, reserve, policy, energy=112) == "start"
    assert choose(PLAN, reserve, policy, energy=111) == "refill"
    assert choose(PLAN, reserve, replace(policy, refill=False), energy=111) == "done"
    fields = READY | dict(target=DIM.target, pool=DIM.pool, energy=70, awakening=99)
    del fields["luck"]
    assert decide(DIM, Screen("ready", fields), reserve, policy, NOW) == "start"
    assert choose(DIM, reserve, policy, **(fields | {"energy": 69})) == "done"
    assert choose(DIM, reserve, policy, **(fields | {"awakening": 100})) == "done"
    for value in (None, -1, 101, True):
        with pytest.raises(Takeover):
            choose(DIM, reserve, policy, **(fields | {"awakening": value}))
    with pytest.raises(Takeover):
        choose(replace(DIM, stop="budget"), **fields)


def test_stops_are_inclusive_and_isolated():
    ledger = Ledger(
        1,
        None,
        None,
        59,
        day=NOW.date().isoformat(),
        totals={DUMP.task: Totals(2, 14, 140), PLAN.task: Totals(10, 80, 600)},
    )
    assert choose(replace(DUMP, stop="rounds", limit=2), ledger) == "done"
    assert choose(replace(DUMP, stop="rounds", limit=3), ledger) == "start"
    assert choose(replace(DUMP, stop="energy", limit=209), ledger) == "done"
    assert choose(replace(DUMP, stop="energy", limit=210), ledger) == "start"
    budget = replace(DUMP, stop="budget")
    assert choose(budget, ledger, replace(POLICY, crystal_budget=59)) == "done"
    assert choose(budget, ledger, replace(POLICY, crystal_budget=60)) == "start"
    assert choose(replace(PLAN, deadline="13:52")) == "done"
    assert choose(replace(PLAN, deadline="13:53")) == "start"


def test_unreconciled_and_overlap():
    for source in (
        Ledger(1, None, "pending", 0),
        Ledger(1, None, None, 0, bag_lock="locked"),
        Ledger(1, Batch("ticket", "online", "running"), None, 0),
        Ledger(1, Batch("scout", "scout", "running"), None, 0),
        Ledger(1, None, None, 0, foreground={"boss": -1}),
    ):
        with pytest.raises(Takeover):
            choose(ledger=source)
    with pytest.raises(Takeover):
        decide(PLAN, Screen("result", READY), EMPTY, POLICY, NOW)


@pytest.mark.parametrize("value", ["", "00:00", "13:52", "13:53", "23:59"])
def test_deadline_is_local_wall_time(value):
    plan = replace(PLAN, deadline=value)
    assert choose(plan) == ("done" if value in {"00:00", "13:52"} else "start")
    utc = NOW.astimezone(timezone.utc)
    assert decide(plan, Screen("ready", READY), EMPTY, POLICY, utc) == (
        "done" if value == "00:00" else "start"
    )
    with pytest.raises(Takeover, match="MissingTimezone"):
        decide(plan, Screen("ready", READY), EMPTY, POLICY, NOW.replace(tzinfo=None))


@pytest.mark.parametrize(
    "value", ["24:00", "23:60", "0:05", "09:0", " 9:30", "09:3 ", "-1:00", "11:00:00", "1234567890", None, 0]
)
def test_invalid_deadline_rejected(value):
    with pytest.raises(Takeover, match="InvalidDeadline"):
        choose(replace(PLAN, deadline=value))
