"""The pinned Alasio loop with simulated game observations and native clean-page handoffs."""

from datetime import timedelta
from threading import get_ident

import pytest
from alasio.base.scheduler.scheduler import AlasioScheduler
from alasio.base.timer import getnow
from msgspec.structs import replace

from sw_core import foreground
from tests import test_arena as rivals
from tests import test_maze as guild
from tests.memory import device_for, scene
from tests.test_boss import service
from tests.test_freebies import Client
from tests.test_gap import Port, daily
from tests.test_harvest import Cluster
from tests.test_mission import Board
from tests.test_scheduler import scheduler as scheduler

FRONT = ("IslandHarvest", "ArenaNPC", "DailyFreebies", "WorldBoss", "GuildMaze", "DailyMission")
GAP = "FarmDailyGap"


def init(host, monkeypatch, names):
    assert isinstance(host, AlasioScheduler)
    host.device = device_for(scene("Island"))
    cfg = host.config
    cfg.cross_set("ProbeAlpha", "Scheduler", "Enable", False)
    for task in names:
        assert not cfg.is_task_enabled(task)
        cfg.cross_set(task, "Scheduler", "Enable", True)
    for task, group, key, value in (
        ("IslandHarvest", "Harvest", "CollectMana", False),
        ("IslandHarvest", "Harvest", "CollectCrystal", False),
        *(("ArenaNPC", "Rival", f"AllowN{i}", False) for i in range(3, 10)),
        ("ArenaNPC", "Rival", "MaxFights", 1),
        *(("DailyFreebies", "Free", k, False) for k in ("Gift", "Rift", "Friends", "Guild", "Rewards")),
        ("ArenaNPC", "Rival", "AllowN1", True),
        ("ArenaNPC", "Rival", "AllowN2", True),
        ("DailyFreebies", "Free", "Wish", True),
        ("GuildMaze", "Maze", "DailyLamps", 1),
        ("GuildMaze", "Maze", "AllowSpeed", True),
        ("GuildMaze", "Maze", "ChestPolicy", "order"),
        (GAP, "Gap", "Essence", True),
        ("FarmAmeriaLucky", "Farming", "Target", "Giant"),
        ("FarmDimension", "Farming", "Target", "Dimension"),
    ):
        cfg.cross_set(task, group, key, value)
    panels = []
    real = foreground.Panel

    def emulate(device, domain, preflight):
        # Intercept only panel recognition. The installed host owns dispatch,
        # the on-disk ledger, task delays, switches, and native hub revalidation.
        if device is not host.device:
            return real(device, domain, preflight)
        current = preflight.__self__
        public = real(device, domain, preflight)
        panels.append((current.task, get_ident(), "enter"))

        def finish():
            assert current.ledger.pending is None
            evidence = public.clean()
            panels.append((current.task, get_ident(), "clean"))
            return evidence

        if domain == "mission":
            board = Board()
            board.clean = finish
            return board
        if domain == "freebies":
            sim = Client()
            sim.page("island")
            sim.then("wish_pick")
            sim.then("wheel_open").add(wish_count=1, wish_wallet=100).mark("wings", sim.positioned(240, 296))
            sim.then("wish_ask").add(prayer_message=True)
            sim.then("wish_accept", box=sim.positioned(-138, 412)).add(wish_count=0, wish_wallet=100).mark(
                "wings", sim.positioned(240, 296)
            ).mark("wish_ask", sim.positioned(245, 395))
            sim.then("wheel_close")
        else:
            sim = {
                "harvest": Cluster,
                "boss": service,
                "arena": rivals.run_frames,
                "maze": lambda: guild.run_frames(energy=250),
            }[domain]()
        if domain in ("freebies", "harvest"):
            check = sim.checked

            def sync(*args, **kwargs):
                sim.record = current.store.read()
                return check(*args, **kwargs)

            sim.checked = sync
        panel = real(sim, domain, preflight)
        panel.go = lambda key: preflight()
        panel.clean = finish
        return panel

    monkeypatch.setattr(foreground, "Panel", emulate)
    return panels


def dispatch(host, task):
    before = getnow()
    assert host._task_loop() is True
    cfg = host.config
    assert cfg.task == task
    due = cfg.Scheduler.NextRun
    assert due.tzinfo and due > before and cfg.saved_enabled(task)
    return due


def assert_turns(panels, names):
    assert panels == [(task, get_ident(), event) for task in names for event in ("enter", "clean")]


def test_mission_off_six_schedules_and_existing_snapshot(scheduler, monkeypatch):
    names = FRONT[:-1] + (GAP,)
    panels = init(scheduler, monkeypatch, names)
    cfg = scheduler.config
    store = scheduler.state
    observed = daily(getnow())
    store.save(replace(store.read(), daily=observed))
    port = scheduler.device.farm_port = Port("Fire")
    deadlines = {task: dispatch(scheduler, task) for task in names}
    assert_turns(panels, FRONT[:-1])
    assert not cfg.saved_enabled("DailyMission")
    assert len(set(deadlines.values())) >= 5
    assert not cfg.get_next_task()[0]
    for task, due in deadlines.items():
        assert cfg.cross_get(task, "Scheduler", "NextRun") == due
    ledger = store.read()
    assert ledger.daily == observed and ledger.batch.task == GAP
    assert port.actions == ["prepare", "start", "minimize"]
    assert ledger.foreground == {"WorldBoss": 20}
    assert ledger.receipts["IslandHarvest"]["extractor"].status == "collected"
    assert ledger.receipts["DailyFreebies"]["wish"].status == "claimed"
    assert ledger.receipts["ArenaNPC"]["n1"].status == "won"
    assert ledger.receipts["GuildMaze"]["lamps"].values["spent"] == 1


def test_background_minimized_then_all_six_front_visits_and_stay_there(scheduler, monkeypatch):
    task = "FarmAmeriaLucky"
    panels = init(scheduler, monkeypatch, [task])
    cfg = scheduler.config
    cfg.cross_set("Device", "Optimization", "WhenTaskQueueEmpty", "stop_game")
    stops = []
    monkeypatch.setattr(scheduler, "StopGame", lambda: stops.append(True))
    port = scheduler.device.farm_port = Port("Giant", price=9)
    farm_due = dispatch(scheduler, task)
    ticket = scheduler.state.read().batch
    assert ticket.status == "running" and port.actions[-1] == "minimize"
    for name in FRONT:
        cfg.cross_set(name, "Scheduler", "Enable", True)
    for name in FRONT:
        dispatch(scheduler, name)
        assert scheduler.state.read().batch == ticket
        assert cfg.cross_get(task, "Scheduler", "NextRun") == farm_due
    assert_turns(panels, FRONT)
    assert not cfg.saved_enabled(GAP) and scheduler.state.read().daily.valid(getnow())
    future = getnow() + timedelta(milliseconds=400)
    cfg.task_delay(target=future, task=task)
    assert scheduler._wait_future(task, future)
    assert not stops and cfg.Optimization.WhenTaskQueueEmpty == "stop_game"
    assert scheduler.state.read().batch == ticket and port.actions == ["prepare", "start", "minimize"]


@pytest.mark.parametrize("enabled", [False, True])
def test_wake_gap_uses_fresh_player_choice(scheduler, monkeypatch, enabled):
    init(scheduler, monkeypatch, ["DailyMission"])
    cfg = scheduler.config
    cfg.cross_set(GAP, "Scheduler", "Enable", enabled)
    cfg.task_delay(minute=45, task=GAP)
    before = cfg.cross_get(GAP, "Scheduler", "NextRun")
    started = getnow()
    recheck = dispatch(scheduler, "DailyMission")
    midnight = (started + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    assert (
        min(midnight, started + timedelta(minutes=30))
        <= recheck
        <= min(midnight, getnow() + timedelta(minutes=30))
    )
    after = cfg.cross_get(GAP, "Scheduler", "NextRun")
    assert cfg.saved_enabled(GAP) == enabled and scheduler.state.read().daily.valid(getnow())
    if enabled:
        assert after <= getnow() and after < before
        scheduler.device.farm_port = Port("Fire")
        dispatch(scheduler, GAP)
        assert scheduler.state.read().batch.task == GAP
    else:
        assert after == before


@pytest.mark.parametrize(
    "task,target,pool,start",
    [("FarmAmeriaLucky", "Giant", "normal", False), ("FarmDimension", "Dimension", "dimension", True)],
)
def test_first_farm_protects_unvisited_boss_without_charging_dimension(
    scheduler, monkeypatch, task, target, pool, start
):
    init(scheduler, monkeypatch, ["WorldBoss", task])
    cfg = scheduler.config
    cfg.task_delay(minute=60, task="WorldBoss")
    port = scheduler.device.farm_port = Port(target, price=9, pool=pool, energy=119)
    dispatch(scheduler, task)
    assert scheduler.state.read().foreground == {"WorldBoss": 30}
    assert ("start" in port.actions) == start
    if not start:
        assert port.actions == ["prepare", "leave"]
        cfg.cross_set("WorldBoss", "Scheduler", "Enable", False)
        assert cfg.wake_if_enabled(task)
        dispatch(scheduler, task)
        assert not scheduler.state.read().foreground
    assert scheduler.state.read().batch.pool == pool and port.actions[-1] == "minimize"


@pytest.mark.parametrize("task", [*FRONT, GAP])
def test_each_entry_can_run_alone(scheduler, monkeypatch, task):
    panels = init(scheduler, monkeypatch, [task])
    if task == GAP:
        scheduler.device.farm_port = Port("Fire")
    dispatch(scheduler, task)
    assert_turns(panels, () if task == GAP else (task,))
    assert all(scheduler.config.saved_enabled(t) == (t == task) for t in (*FRONT, GAP))
    if task == GAP:
        assert scheduler.state.read().batch is None and not scheduler.device.farm_port.actions


@pytest.mark.parametrize(
    "task,target,pool,starts",
    [("FarmAmeriaLucky", "Giant", "normal", False), ("FarmDimension", "Dimension", "dimension", True)],
)
def test_maze_and_boss_reserve_only_unspent_tickets(scheduler, monkeypatch, task, target, pool, starts):
    from sw_core.state import Receipt

    init(scheduler, monkeypatch, ["WorldBoss", "GuildMaze", task])
    cfg = scheduler.config
    for name in ("WorldBoss", "GuildMaze"):
        cfg.task_delay(minute=60, task=name)
    cfg.cross_set("GuildMaze", "Maze", "DailyLamps", 4)
    cfg.cross_set("GuildMaze", "Maze", "ReservePerLamp", 7)
    observed = getnow()
    stock = Receipt(
        observed.date().isoformat(), int(observed.timestamp()), "observed", values={"spent": 2, "left": 3}
    )
    store = scheduler.state
    store.save(replace(store.read(), receipts={"GuildMaze": {"lamps": stock}}))
    port = scheduler.device.farm_port = Port(target, price=9, pool=pool, energy=133)
    dispatch(scheduler, task)
    assert store.read().foreground == {"WorldBoss": 30, "GuildMaze": 14}
    assert ("start" in port.actions) == starts
    if not starts:
        assert port.actions == ["prepare", "leave"]
        editor = scheduler.create_config()
        editor.cross_set("GuildMaze", "Scheduler", "Enable", False)
        editor.release()
        assert cfg.wake_if_enabled(task)
        dispatch(scheduler, task)
        assert store.read().foreground == {"WorldBoss": 30}
    assert store.read().batch.pool == pool and port.actions[-1] == "minimize"


def test_maze_estimate_is_independent_from_the_actual_price(scheduler, monkeypatch):
    init(scheduler, monkeypatch, ["GuildMaze"])
    cfg = scheduler.config
    cfg.cross_set("GuildMaze", "Maze", "ReservePerLamp", 12)
    assert scheduler._reserve(scheduler.state, getnow()).foreground == {"GuildMaze": 12}
    dispatch(scheduler, "GuildMaze")
    ledger = scheduler.state.read()
    assert ledger.foreground == {} and ledger.receipts["GuildMaze"]["lamps"].values["cost"] == 5
    assert not scheduler._reserve(scheduler.state, getnow()).foreground
    assert scheduler._reserve(scheduler.state, getnow() + timedelta(days=1)).foreground == {"GuildMaze": 12}


def test_observation_only_target_yields_without_opening_game_panel(scheduler, monkeypatch):
    task = "FarmDimension"
    init(scheduler, monkeypatch, [task])
    scheduler.config.cross_set(task, "Farming", "Target", "DimensionRaid")
    dev = scheduler.device
    before = getnow()
    due = dispatch(scheduler, task)
    assert before + timedelta(minutes=15) <= due <= getnow() + timedelta(minutes=15)
    assert "farm_port" not in dev.__dict__ and dev.driver.count == 0 and not dev.driver.inputs
    assert scheduler.state.read().batch is None


def test_no_snapshot_without_injected_controller(scheduler):
    assert scheduler.device.runtime is None
    cfg = scheduler.config
    cfg.cross_set("ProbeAlpha", "Scheduler", "Enable", False)
    cfg.cross_set(GAP, "Scheduler", "Enable", True)
    cfg.cross_set(GAP, "Gap", "Essence", True)
    before = getnow()
    due = dispatch(scheduler, GAP)
    assert before + timedelta(minutes=15) <= due <= getnow() + timedelta(minutes=15)
    assert "farm_port" not in scheduler.device.__dict__
    assert scheduler.state.read().batch is None


def test_wake_rereads_external_enable_with_old_false_snapshot(scheduler):
    cfg = scheduler.config
    cfg.task_delay(minute=90, task=GAP)
    assert not cfg.is_task_enabled(GAP)
    other = scheduler.create_config()
    other.cross_set(GAP, "Scheduler", "Enable", True)
    assert not cfg.is_task_enabled(GAP)
    assert cfg.wake_if_enabled(GAP)
    current = scheduler.create_config()
    assert current.saved_enabled(GAP)
    assert current.cross_get(GAP, "Scheduler", "NextRun") <= getnow()
    other.release()
    current.release()


@pytest.mark.parametrize("task", ["IslandHarvest", GAP])
def test_disable_between_queue_selection_and_switch(scheduler, monkeypatch, task):
    panels = init(scheduler, monkeypatch, [task])
    port = scheduler.device.farm_port = Port("Fire")
    store = scheduler.state
    store.save(replace(store.read(), daily=daily(getnow())))
    real_switch = scheduler._on_task_switch

    def switch(name):
        assert task == name
        editor = scheduler.create_config()
        editor.cross_set(task, "Scheduler", "Enable", False)
        editor.release()
        real_switch(name)

    monkeypatch.setattr(scheduler, "_on_task_switch", switch)
    assert scheduler._task_loop() is True
    assert not scheduler.config.saved_enabled(task)
    assert not port.actions and not panels and not store.read().batch and not store.read().receipts


@pytest.mark.parametrize(
    "task,group,option,initial,revoked",
    [("GuildMaze", "Maze", "DailyLamps", 1, 0), ("DailyMission", "Mission", "SummonUnknown", True, False)],
)
def test_revoke_suboption_after_queue_selection(
    scheduler, monkeypatch, task, group, option, initial, revoked
):
    panels = init(scheduler, monkeypatch, [task])
    cfg = scheduler.config
    if task == "DailyMission":
        cfg.cross_set(task, group, "ClaimRows", False)
        cfg.cross_set(task, group, "ClaimTiers", False)
    cfg.cross_set(task, group, option, initial)
    real_switch = scheduler._on_task_switch

    def switch(name):
        assert name == task and cfg.cross_get(task, group, option) == initial
        editor = scheduler.create_config()
        editor.cross_set(task, group, option, revoked)
        editor.release()
        real_switch(name)

    monkeypatch.setattr(scheduler, "_on_task_switch", switch)
    dispatch(scheduler, task)
    assert_turns(panels, (task,))
    state = scheduler.state.read()
    assert not state.receipts and not state.foreground and not state.pending
    if task == "DailyMission":
        assert state.daily.rows["summon"].current == 0
