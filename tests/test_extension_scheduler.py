"""Installed Alasio, durable profiles, the real entry adapters and one controller owner."""

from datetime import timedelta
from threading import get_ident

import pytest
from alasio.base.scheduler.scheduler import AlasioScheduler
from alasio.base.timer import getnow
from msgspec.structs import replace

from module import main
from sw_core import foreground
from sw_core.contracts import LedgerError, Takeover
from sw_core.state import Batch
from tests import test_guild, test_tower
from tests.memory import active_ticket, device_for, scene
from tests.test_front_scheduler import dispatch
from tests.test_scheduler import scheduler as scheduler

FRONT = (
    "MagicShopIsland",
    "MagicShopGuild",
    "GuildNPC",
    "WeeklyCraft",
    "ExchangeShopWeekly",
    "ExchangeShopMonthly",
    "GuildSubjugation",
    "ToA",
)
EXCLUSIVE = (
    "FarmAmeriaLucky",
    "FarmDimension",
    "FarmSpecialMonster",
    "FarmDailyGap",
    "FarmEnergyDump",
    "ScoutBattle",
)
ADDITIONS = FRONT + ("FarmSpecialMonster", "ScoutBattle")


def setup(host, tasks):
    assert isinstance(host, AlasioScheduler)
    cfg = host.config
    cfg.cross_set("ProbeAlpha", "Scheduler", "Enable", False)
    for name in ADDITIONS:
        assert not cfg.is_task_enabled(name)
    for name in tasks:
        cfg.cross_set(name, "Scheduler", "Enable", True)
    return cfg


def test_ten_disabled_extensions_and_conservative_groups(scheduler):
    cfg = setup(scheduler, ())
    for name in FRONT[:2]:
        assert cfg.cross_get(name, "Magic", "ManaBudget") == 0
        assert not any(
            cfg.cross_get(name, "Magic", "Quantity" + k)
            for k in ("UnknownScroll", "MysticalScroll", "EngravedScroll", "AccuracyGem")
        )
    for task, key in zip(FRONT[3:6], ("Craft", "Weekly", "Monthly"), strict=True):
        for item in cfg.cross_get(task, key, "Order"):
            assert cfg.cross_get(task, key, "Quantity" + item) == 0
    assert cfg.cross_get("WeeklyCraft", "Craft", "BudgetMana") == 0
    for name in ("NormalTarget", "HardTarget"):
        assert cfg.cross_get("ToA", "Tower", name) == 0
    assert cfg.cross_get("GuildNPC", "GuildRival", "Mode") == "window"
    assert cfg.cross_get("GuildSubjugation", "Subjugation", "Mode") == "window"
    assert not cfg.cross_get("ScoutBattle", "Scout", "OverrideLuck")
    for task, key in (("FarmSpecialMonster", "Special"), ("ScoutBattle", "Scout")):
        assert cfg.cross_get(task, key, "Target") == "Unset"
        assert cfg.cross_get(task, key, "QuoteOnly") and not cfg.cross_get(task, key, "EnergyBudget")


def lease(owner, now):
    if owner in ("FarmSpecialMonster", "ScoutBattle"):
        stamp = int(now.timestamp())
        return Batch(
            "owned",
            "scout" if owner == "ScoutBattle" else "special",
            "running",
            task=owner,
            target="Giant" if owner == "ScoutBattle" else "Secret",
            started=stamp - 10,
            due=stamp + 7190,
            observed_at=stamp - 5,
            duration=7200,
        )
    pool = "dimension" if owner == "FarmDimension" else "normal"
    return replace(active_ticket(now, pool=pool), task=owner)


@pytest.mark.parametrize("owner", EXCLUSIVE)
def test_every_other_exclusive_owner_delays_before_accessing_screen(scheduler, owner):
    names = [n for n in EXCLUSIVE if n != owner]
    cfg = setup(scheduler, names)
    cfg.cross_set("ScoutBattle", "Scout", "OverrideLuck", True)
    cfg.cross_set("ScoutBattle", "Scout", "EnergyBudget", 3000)
    cfg.cross_set("ScoutBattle", "Scout", "Target", "Giant")
    cfg.cross_set("FarmSpecialMonster", "Special", "Target", "Secret")
    now = getnow()
    ticket = lease(owner, now)
    store = scheduler.state
    before = store.save(replace(store.read(), batch=ticket))
    for name in names:
        due = dispatch(scheduler, name)
        assert int(due.timestamp()) == ticket.due
        assert store.read() == before
        assert scheduler.device.runtime is None
    assert not cfg.saved_enabled(owner)


@pytest.mark.parametrize("owner", ("ScoutBattle", "FarmSpecialMonster"))
def test_foreground_defers_without_adopting_an_unreviewed_extension(scheduler, owner):
    setup(scheduler, FRONT)
    store = scheduler.state
    ticket = lease(owner, getnow())
    before = store.save(replace(store.read(), batch=ticket))
    for name in FRONT:
        assert int(dispatch(scheduler, name).timestamp()) == ticket.due
        assert scheduler.device.runtime is None and store.read() == before


def test_foreground_chains_single_floor_then_yields_to_the_same_batch(scheduler, monkeypatch):
    # Pin the business clock to daytime, including when the suite itself runs at midnight.
    now = (getnow() + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(main, "getnow", lambda: now)
    scheduler.device = device_for(scene("Island"))
    cfg = setup(scheduler, FRONT)
    cfg.cross_set("ToA", "Tower", "NormalTarget", 50)
    cfg.cross_set("ToA", "Tower", "Strategy", "adaptive")
    cfg.cross_set("Device", "Optimization", "WhenTaskQueueEmpty", "stop_game")
    store = scheduler.state
    ticket = lease("FarmEnergyDump", now)
    store.save(replace(store.read(), batch=ticket))
    events = []
    panels = []
    real = foreground.Panel

    def observe(device, domain, preflight):
        if device is not scheduler.device:
            return real(device, domain, preflight)
        ctx = preflight.__self__
        public = real(device, domain, preflight)
        assert ctx.ledger.batch == ticket and ctx.ledger.protect_online
        events.append((ctx.task, get_ident(), "enter"))
        clean = public.clean
        panel = public
        if domain in ("guild", "tower"):
            if domain == "tower":
                sim = test_tower.simulate(first=21)
            else:
                closed = ctx.task == "GuildSubjugation"
                sim = test_guild.simulate(closed=closed)
                if closed:
                    future = now + timedelta(days=2)
                    sim.frames[2].fields["begins"] = future.strftime("开启时间：%Y-%m-%d %H:%M")
            panels.append(sim)
            panel = sim.ctx.panel

        def finish():
            ctx.check()
            assert not ctx.ledger.pending and ctx.ledger.batch == ticket
            events.append((ctx.task, get_ident(), "exit"))
            return clean()

        panel.clean = finish
        return panel

    monkeypatch.setattr(foreground, "Panel", observe)
    deadlines = {name: dispatch(scheduler, name) for name in FRONT}
    assert len(set(deadlines.values())) >= 4
    assert events == [(n, get_ident(), event) for n in FRONT for event in ("enter", "exit")]
    assert all(cfg.cross_get(n, "Scheduler", "NextRun") == due for n, due in deadlines.items())
    assert panels[-1].calls.count("launch") == 1 and "autoRun" not in panels[-1].calls
    state = store.read()
    assert state.tower["normal"].floor == 21 and state.front_spent == 4 and state.protect_online
    assert state.receipts["GuildSubjugation"]["opening"].status == "closed"
    assert not cfg.saved_enabled("DailyMission") and not scheduler.device.driver.inputs


def test_pending_and_invalid_lease_never_grant_a_second_owner(scheduler):
    now = getnow()
    ledger = scheduler.state.read()
    active = lease("FarmSpecialMonster", now)
    for invalid in (
        replace(active, task=""),
        replace(active, started=int(now.timestamp()) + 5),
        replace(active, ticket="used"),
    ):
        with pytest.raises(Takeover):
            scheduler._lease_due(replace(ledger, batch=invalid, last_ticket="used"), "ScoutBattle", now)
    with pytest.raises(LedgerError):
        scheduler._lease_due(replace(ledger, batch=active, pending="intent"), "ScoutBattle", now)


@pytest.mark.parametrize(
    "task,group,field,value",
    [
        ("MagicShopGuild", "Magic", "ManaBudget", 50),
        ("MagicShopGuild", "GameDevice", "Serial", "another_device"),
        ("MagicShopIsland", "GameDevice", "AdbPath", "changed"),
        ("MagicShopGuild", "Magic", "QuantityUnknownScroll", 1),
        ("MagicShopIsland", "Scheduler", "Enable", False),
        ("WeeklyCraft", "Craft", "QuantityReappraisal", 1),
        ("WeeklyCraft", "Craft", "BudgetMana", 500),
        ("ToA", "General", "ForegroundReserve", 501),
        ("ToA", "Scheduler", "Enable", False),
        ("ExchangeShopWeekly", "Weekly", "QuantityHonorScroll", 1),
        ("ExchangeShopMonthly", "Monthly", "BudgetHonor", 25),
        ("ExchangeShopMonthly", "General", "ManaPercent", 15),
    ],
)
def test_payments_recheck_saved_grants_without_rebinding(scheduler, task, group, field, value):
    cfg = setup(scheduler, (task,))
    cfg.release()
    cfg.init_task(task)
    check = cfg.purchase_guard()
    assert check()
    other = main.Config(cfg.config_name)
    try:
        if group == "GameDevice":
            other.cross_set("General", group, field, value)
        elif group == "General":
            other.cross_set(group, "ResourcePolicy", field, value)
        else:
            other.cross_set(task, group, field, value)
    finally:
        other.release()
    assert not check() and cfg.task == task
