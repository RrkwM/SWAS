"""Independent P4 clocks and indivisible spend receipts on the real file ledger."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import msgspec
import pytest

from sw_core.contracts import LedgerError, Policy, Takeover
from sw_core.cycles import Order, calendar_window, order_allowed, order_updates, shop_window
from sw_core.foreground import ExclusiveVisit, Visit
from sw_core.state import Batch, Cycle, Ledger, StateStore, TowerProgress

NOW = datetime(2026, 12, 16, 10, tzinfo=timezone(timedelta(hours=8)))
BASE = Order("scroll", "mana", 1, 99, 1000, 5)
POLICY = Policy(20, False, False, 0, False, False, False)


def context(root, now=NOW, task="fast", cls=Visit):
    device = SimpleNamespace(manifest=SimpleNamespace(activities={"test": SimpleNamespace(catalog={})}))
    return cls(device, "test", task, StateStore(root, "a"), POLICY, now)


def test_migrate_exact_v3_with_unsettled_values(tmp_path):
    store = StateStore(tmp_path, "a")
    store.path.parent.mkdir()
    b = Batch("batch", "online", "running", task="legacy", started=1, minimized=True)
    source = Ledger(95, b, "blocked", 555, friend_spent=30, bag_lock="bag", paid_floor=2, front_spent=10)
    raw = store._pack(source, 3)
    store.path.write_bytes(raw)
    assert store.read() == source and store.path.read_bytes() == raw
    with pytest.raises(LedgerError):
        store.read().require_reconciled()
    saved = store.save(source)
    assert msgspec.json.decode(store.path.read_bytes())["version"] == 4
    assert saved == msgspec.structs.replace(source, revision=96)
    for change in (
        {"shop_refresh": {"fast": 90}},
        {"cycles": {"weekly": Cycle(5, 22)}},
        {"tower": {"normal": TowerProgress(1, 11, 2)}},
        {"batch": Batch("special", "special", "starting")},
        {"batch": Batch("explore", "scout", "running", duration=7200)},
        {"batch": Batch("drop", "online", "running", fragments=0)},
    ):
        store.path.write_bytes(store._pack(msgspec.structs.replace(saved, **change), 3))
        with pytest.raises(LedgerError, match="InvalidLegacy"):
            store.read()


@pytest.mark.parametrize(
    ("kind", "start", "end"),
    [
        ("weekly", (2026, 12, 14, 0), (2026, 12, 21, 0)),
        ("monthly", (2026, 12, 1, 0), (2027, 1, 1, 0)),
        ("tower", (2026, 12, 15, 13), (2027, 1, 15, 13)),
    ],
)
def test_calendar_clocks_are_local_half_open(kind, start, end):
    left = datetime(*start, tzinfo=NOW.tzinfo)
    right = datetime(*end, tzinfo=NOW.tzinfo)
    a = calendar_window(NOW, kind)
    assert a.start == int(left.timestamp()) and a.due == right
    assert a == calendar_window(left, kind) == calendar_window(right - timedelta(microseconds=1), kind)
    assert calendar_window(left - timedelta(microseconds=1), kind).due == left
    assert calendar_window(right, kind).start == int(right.timestamp())


def test_shop_countdown_restart_jitter_and_period_limit(tmp_path):
    slot = context(tmp_path)
    cycle = shop_window(slot, 600, 3600)
    assert cycle.due == NOW + timedelta(minutes=10)
    assert order_allowed(slot, cycle, BASE)
    assert not order_allowed(slot, cycle, replace(BASE, cost=200))
    assert not order_allowed(slot, cycle, replace(BASE, cost=101, balance=505))
    slot.begin("buy")
    slot.finish(**order_updates(slot, cycle, BASE))
    again = context(tmp_path, NOW + timedelta(seconds=22))
    assert shop_window(again, 581, 3600) == cycle
    assert order_allowed(again, cycle, replace(BASE, cost=100, balance=901))
    assert not order_allowed(again, cycle, replace(BASE, cost=101, balance=1800))
    assert not order_allowed(again, cycle, replace(BASE, limit=1))
    with pytest.raises(Takeover):
        shop_window(again, 3521, 3600)
    other = context(tmp_path, task="slow")
    second = shop_window(other, 7 * 3600, 8 * 3600)
    assert order_allowed(other, second, replace(BASE, limit=1))
    with pytest.raises(Takeover):
        order_updates(other, second, BASE)
    resumed = context(tmp_path, cycle.due)
    with pytest.raises(Takeover):
        order_allowed(resumed, cycle, BASE)
    new = shop_window(resumed, 3600, 3600)
    assert order_allowed(resumed, new, replace(BASE, limit=1))


@pytest.mark.parametrize("currency", ["Crystal", "Guild", "Medal", "Honor", "Coin"])
def test_missing_budget_and_no_blind_retry(tmp_path, currency):
    a = context(tmp_path)
    q = replace(BASE, currency=currency)
    period = calendar_window(a.now, "weekly")
    assert not order_allowed(a, period, q)
    q = replace(q, budget=q.cost)
    assert order_allowed(a, period, q)
    a.begin("buy")
    with pytest.raises(LedgerError, match="Pending"):
        context(tmp_path)
    a.finish(**order_updates(a, period, q))
    assert not order_allowed(context(tmp_path), period, q)
    assert order_allowed(context(tmp_path), period, replace(q, currency="other"))
    changed = context(tmp_path, period.due)
    assert order_allowed(changed, calendar_window(period.due, "weekly"), q)


@pytest.mark.parametrize("currency", ["mana", "Crystal", "Guild", "Medal", "Honor", "Coin"])
def test_zero_waives_only_the_extra_currency_cap(tmp_path, currency):
    ctx = context(tmp_path)
    period = calendar_window(ctx.now, "weekly")
    order = replace(BASE, currency=currency, budget=0)
    assert order_allowed(ctx, period, order)
    assert not order_allowed(ctx, period, replace(order, balance=98))
    assert not order_allowed(ctx, period, replace(order, limit=0))
    for invalid in (False, -1):
        with pytest.raises(Takeover, match="InvalidOrder"):
            order_allowed(ctx, period, replace(order, budget=invalid))
    ctx.begin_order("buy")
    ctx.finish(**order_updates(ctx, period, order))
    again = context(tmp_path)
    assert order_allowed(again, period, order)
    assert not order_allowed(again, period, replace(order, limit=1))
    assert not order_allowed(again, period, replace(order, budget=197))
    assert order_allowed(again, period, replace(order, budget=198))
    if currency == "mana":
        assert not order_allowed(again, period, replace(order, cost=101))
        assert not order_allowed(again, period, replace(order, balance=495))


@pytest.mark.parametrize("mode", ["scout", "special"])
def test_one_exclusive_lease_across_all_owners(tmp_path, mode):
    a = context(tmp_path, cls=ExclusiveVisit)
    now = int(NOW.timestamp())
    ticket = Batch("fresh", mode, "running", task=a.task, started=now, due=now + 3600, duration=3600)
    a.save(batch=ticket)
    with pytest.raises(Takeover, match="BusyLane"):
        context(tmp_path, task="another", cls=ExclusiveVisit)
    with pytest.raises(Takeover, match="BusyLane"):
        a.available(300)
    assert context(tmp_path, cls=ExclusiveVisit).ledger.batch == ticket
    a.save(batch=None, last_ticket=ticket.ticket)
    assert context(tmp_path, task="another", cls=ExclusiveVisit).available(300) == 300


@pytest.mark.parametrize("period", [3600, 28800])
def test_timer_boundary_cannot_overlap_receipts_or_reset_a_cap(tmp_path, period):
    first = context(tmp_path)
    old = shop_window(first, 60, period)
    order = replace(BASE, budget=105)
    first.begin("buy")
    first.finish(**order_updates(first, old, order))
    same = context(tmp_path, NOW + timedelta(seconds=59))
    assert not order_allowed(same, old, replace(order, cost=7))
    with pytest.raises(Takeover, match="ChangedShopClock"):
        shop_window(same, period, period)
    next_shelf = context(tmp_path, old.due)
    with pytest.raises(Takeover, match="StaleShopClock"):
        shop_window(next_shelf, 3, period)
    window = shop_window(next_shelf, period - 2, period)
    assert window.start == int(old.due.timestamp())
    assert order_allowed(next_shelf, window, order)
    next_shelf.begin("buy")
    next_shelf.finish(**order_updates(next_shelf, window, order))
    recovered = context(tmp_path, old.due + timedelta(seconds=2))
    assert shop_window(recovered, period - 5, period) == window
    assert not order_allowed(recovered, window, replace(order, limit=1))
    with pytest.raises(Takeover, match="ConflictingShopClock"):
        order_allowed(recovered, replace(window, due=window.due + timedelta(seconds=1)), order)


@pytest.mark.parametrize(
    "cycle",
    [
        Cycle(1, 1),
        Cycle(1, 2, {"a": 1}, {"mana": 3}),
        Cycle(1, 2, {"a": 1}, {"mana": 4}, 3),
        Cycle(1, 2, {"a": 0}, {"rare": 1}),
        Cycle(1, 2, {"a": 1}, {"rare": 0}),
    ],
)
def test_invalid_receipt_never_grants_a_fresh_budget(cycle):
    with pytest.raises(LedgerError, match="InvalidCycleReceipt"):
        Ledger(1, None, None, 0, cycles={"a": cycle}).require_reconciled()
