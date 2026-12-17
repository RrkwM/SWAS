"""Real Alasio lifecycle with isolated disposable profiles and in-memory input only."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4
from zipfile import ZipFile

import cv2
import numpy as np
import pytest
from alasio.backend.worker.bridge import BackendBridge
from alasio.base.exception import (
    GameNotRunningError,
    GamePageUnknownError,
    GameStuckError,
    RequestHumanTakeover,
)
from alasio.base.scheduler.scheduler import SchedulerError
from alasio.base.scheduler.task_record import (
    TaskRecord,
    TaskTooManyExecutionsError,
    TaskTooManyFailuresError,
)
from alasio.base.state import TaskState
from alasio.base.timer import getnow
from alasio.ext import env
from alasio.ext.path import PathStr

from module.device import MaaDevice
from module.main import Scheduler
from sw_core.contracts import Policy, Stuck, Takeover, UnknownPage
from sw_core.state import Batch, Ledger
from tests.memory import device_for, scene


@pytest.fixture
def scheduler(tmp_path, monkeypatch):
    monkeypatch.setattr(env, "PROJECT_ROOT", PathStr.new(str(tmp_path)))
    monkeypatch.setenv("SWAS_DEV_OFFLINE", "1")
    TaskRecord().clear()
    host = Scheduler("Test" + uuid4().hex[:10])
    assert isinstance(host.device, MaaDevice) and host.device.runtime is None
    assert not host.config.is_task_enabled("IslandHarvest")
    assert not host.config.is_task_enabled("ArenaNPC")
    # Both built-in restart entries are due at startup and must yield safely.
    assert host._task_loop() is False
    yield host
    host.config.release()
    TaskRecord().clear()


def _stub_delay(host, *names, minutes=15):
    for name in names:

        def run(task=name):
            host.config.task_delay(target=getnow() + timedelta(minutes=minutes))
            host.config.task_stop()

        setattr(host, name, run)


def test_priority_and_next_run(scheduler):
    """P0-06. Actual dispatch in DSL order, then a different ordering by deadline."""
    cfg = scheduler.config
    _stub_delay(scheduler, "IslandHarvest", "ArenaNPC")
    cfg.cross_set("IslandHarvest", "Scheduler", "Enable", True)
    cfg.cross_set("ArenaNPC", "Scheduler", "Enable", True)
    pending, _, _ = cfg.get_next_task()
    assert [t.TaskName for t in pending] == ["IslandHarvest", "ArenaNPC"]
    before = getnow()
    for name in ("IslandHarvest", "ArenaNPC"):
        assert scheduler._task_loop() is True
        assert cfg.task == name
        assert before + timedelta(minutes=15) <= cfg.Scheduler.NextRun <= getnow() + timedelta(minutes=15)
    # Keep the lifecycle entries beyond the deadlines even when testing near midnight.
    for name in ("RestartDevice", "RestartGame"):
        cfg.task_delay(minute=60, task=name)
    cfg.task_delay(target=getnow() + timedelta(seconds=2), task="ArenaNPC")
    pending, waiting, first = cfg.get_next_task()
    assert not pending and first.TaskName == "ArenaNPC"
    assert waiting[1].TaskName == "IslandHarvest"
    assert scheduler._task_loop() is True
    assert cfg.task == "ArenaNPC" and getnow() >= first.NextRun


def test_wake_respects_disable(scheduler):
    """P0-08. Verify the persisted row as well as the return value."""
    cfg = scheduler.config
    cfg.cross_set("ArenaNPC", "Scheduler", "Enable", True)
    cfg.cross_set("ArenaNPC", "Scheduler", "Enable", False)
    cfg.task_delay(minute=30, task="ArenaNPC")
    future = cfg.cross_get("ArenaNPC", "Scheduler", "NextRun")
    assert not cfg.wake_if_enabled("ArenaNPC")
    cfg.release()
    cfg.init_task()
    assert not cfg.is_task_enabled("ArenaNPC")
    assert cfg.cross_get("ArenaNPC", "Scheduler", "NextRun") == future
    cfg.cross_set("ArenaNPC", "Scheduler", "Enable", True)
    assert cfg.wake_if_enabled("ArenaNPC")
    assert cfg.cross_get("ArenaNPC", "Scheduler", "NextRun") <= getnow()


def test_wake_after_external_disable(scheduler):
    """A worker may still hold the previous snapshot when the user turns off a task."""
    cfg = scheduler.config
    cfg.cross_set("ArenaNPC", "Scheduler", "Enable", True)
    cfg.task_delay(minute=40, task="ArenaNPC")
    deadline = cfg.cross_get("ArenaNPC", "Scheduler", "NextRun")
    editor = Scheduler(scheduler.config_name).config
    editor.cross_set("ArenaNPC", "Scheduler", "Enable", False)
    assert cfg.is_task_enabled("ArenaNPC")
    assert not cfg.wake_if_enabled("ArenaNPC")
    check = Scheduler(scheduler.config_name).config
    assert not check.is_task_enabled("ArenaNPC")
    assert check.cross_get("ArenaNPC", "Scheduler", "NextRun") == deadline


def test_only_future_restarts_do_not_spin(scheduler):
    host = Scheduler(scheduler.config_name)
    pending, waiting, first = host.config.get_next_task()
    assert not pending and len(waiting) == 2
    assert host._skip_first_tasks(pending, first) is False


@pytest.mark.parametrize("change", ["disable", "postpone", "higher_priority"])
def test_short_wait_revalidates_before_dispatch(scheduler, monkeypatch, change):
    """Commit a different selection from a second config during the first real wait tick."""
    cfg = scheduler.config
    cfg.cross_set("ArenaNPC", "Scheduler", "Enable", True)
    cfg.task_delay(target=getnow() + timedelta(seconds=2), task="ArenaNPC")
    editor = Scheduler(scheduler.config_name).config
    stop = BackendBridge().scheduler_stopping
    wait = stop.wait
    edited = False

    def update(timeout):
        nonlocal edited
        if not edited:
            edited = True
            if change == "disable":
                editor.cross_set("ArenaNPC", "Scheduler", "Enable", False)
            elif change == "postpone":
                editor.task_delay(minute=60, task="ArenaNPC")
            else:
                editor.cross_set("IslandHarvest", "Scheduler", "Enable", True)
        return wait(timeout)

    monkeypatch.setattr(stop, "wait", update)
    monkeypatch.setattr(scheduler, "ArenaNPC", lambda: pytest.fail("stale dispatch"))
    assert scheduler._task_loop() is False
    assert edited


@pytest.mark.parametrize("failure", [True, False], ids=["failures", "frequency"])
def test_circuit_breaker(scheduler, failure, monkeypatch):
    """P0-09. Inject at the task entry and keep the host exception handling intact."""
    scheduler.config.cross_set("IslandHarvest", "Scheduler", "Enable", True)

    def injected():
        if failure:
            raise GameNotRunningError("offline injection")
        # No delay simulates a task that forgets to yield.

    monkeypatch.setattr(scheduler, "IslandHarvest", injected)
    limit = 3 if failure else 4
    kind = TaskTooManyFailuresError if failure else TaskTooManyExecutionsError
    for _ in range(limit - 1):
        assert scheduler._task_loop() is True
        assert scheduler.config.task == "IslandHarvest"
        if failure:
            # The real error handler inserts RestartGame. Its lifecycle entry delays itself.
            assert scheduler._task_loop() is True
            assert scheduler.config.task == "RestartGame"
    with pytest.raises(SchedulerError) as exc:
        scheduler._task_loop()
    cause = exc.value.__context__
    assert isinstance(cause, kind)
    assert cause.task == "IslandHarvest" and cause.actual == limit


def test_policy_boundaries(scheduler):
    p = scheduler.config.policy()
    assert p == Policy(20, False, False, 0, False, False, False)
    assert p.permits_mana(1000, 199) and not p.permits_mana(1000, 200)
    assert not p.permits_mana(1000, 150, 50) and not p.permits_mana(3, 4)
    assert not p.permits_crystals_for_refill(500, 60, 0)
    enabled = replace(p, refill=True, crystal_refill=True, crystal_budget=100)
    assert enabled.permits_crystals_for_refill(500, 60, 40)
    assert not enabled.permits_crystals_for_refill(500, 60, 41)
    scheduler.config.cross_set("General", "ResourcePolicy", "ManaPercent", 35)
    for task in ("IslandHarvest", "ArenaNPC"):
        scheduler.config.release()
        scheduler.config.init_task(task)
        assert scheduler.config.policy().mana_percent == 35


@pytest.mark.parametrize(
    "fault,host_error",
    [
        (UnknownPage, GamePageUnknownError),
        (Stuck, GameStuckError),
        (Takeover, RequestHumanTakeover),
        (RequestHumanTakeover, RequestHumanTakeover),
    ],
)
def test_error_routing(scheduler, monkeypatch, tmp_path, fault, host_error):
    frame = scene("Island")
    frame[320:360, 300:400] = (255, 0, 0)
    scheduler.device = device_for(frame)
    scheduler.device.screenshot()

    def failure():
        raise fault("MemoryInjection")

    monkeypatch.setattr(scheduler, "IslandHarvest", lambda: scheduler.execute(failure))
    monkeypatch.setattr("alasio.base.scheduler.scheduler.interruptable_sleep", lambda seconds: None)
    with pytest.raises(host_error):
        scheduler.execute(failure)
    if fault is Stuck:
        assert scheduler._run_task("IslandHarvest") is False
        assert scheduler.config.cross_get("RestartGame", "Scheduler", "NextRun") <= getnow()
    else:
        with pytest.raises(SchedulerError) as err:
            scheduler._run_task("IslandHarvest")
        assert isinstance(err.value.__context__, host_error)
        assert scheduler.config.cross_get("RestartGame", "Scheduler", "NextRun") > getnow()
    [archive] = list((tmp_path / "log/error").glob("*.zip"))
    with ZipFile(archive) as z:
        assert z.read("log.txt")
        [file] = [name for name in z.namelist() if name.endswith(".webp")]
        assert np.array_equal(cv2.imdecode(np.frombuffer(z.read(file), np.uint8), 1), frame)


def test_pending_transaction_stops_before_operation(scheduler):
    scheduler.state.save(Ledger(1, None, "tx", 1))
    with pytest.raises(RequestHumanTakeover, match="PendingConfirmation"):
        scheduler.execute(lambda: pytest.fail("replayed transaction"))


def test_real_idle_and_wake(scheduler, monkeypatch):
    class Scratch(TaskState):
        visits: int = 0

    scheduler.device = device_for(scene("Island"))
    cfg = scheduler.config
    cfg.cross_set("IslandHarvest", "Scheduler", "Enable", True)
    cfg.cross_set("Device", "Optimization", "WhenTaskQueueEmpty", "stop_game")
    stops = []
    monkeypatch.setattr(scheduler, "StopGame", lambda: stops.append("stop"))
    for n, mode in enumerate(["online", "scout", None]):
        batch = Batch("ticket", mode, "running") if mode else None
        stamp = scheduler.state.save(Ledger(n + 1, batch, None, 10 + n))
        Scratch.visits = 9
        scheduler.device.screenshot()
        scheduler._on_task_switch("IslandHarvest")
        assert (
            Scratch.visits == 0 and scheduler.device.image is None and not scheduler.device.screenshot_deque
        )
        Scratch.visits = 12
        scheduler.device.screenshot()
        future = getnow() + timedelta(milliseconds=320)
        cfg.task_delay(target=future, task="IslandHarvest")
        assert scheduler._wait_future("IslandHarvest", future)
        assert Scratch.visits == 0 and scheduler.device.image is None
        assert scheduler.state.read() == stamp and len(stops) == n
        assert cfg.Optimization.WhenTaskQueueEmpty == "stop_game"
    scheduler.state.path.write_bytes(b"corrupt")
    with pytest.raises(SchedulerError):
        scheduler._wait_future("IslandHarvest", getnow() + timedelta(seconds=1))
    assert len(stops) == 2


def test_profile_rename_copy_and_reuse(scheduler):
    from alasio.config.table.scan import ScanTable

    from sw_core.contracts import LedgerError

    before = scheduler.config_name
    renamed = "Moved" + uuid4().hex[:10]
    copied = "Copy" + uuid4().hex[:10]
    state = scheduler.state
    receipt = state.save(Ledger(1, Batch("owned", "online", "running"), "pending", 60))
    scheduler.config.release()
    scan = ScanTable()
    scan.config_rename(before, renamed)
    assert Scheduler(renamed).state.read() == receipt
    scan.config_copy(renamed, copied)
    with pytest.raises(LedgerError):
        Scheduler(copied).state.read()
    scan.config_add(before, scheduler.config.mod)
    assert Scheduler(before).state.read() == Ledger(1, None, None, 0)
    assert Scheduler(renamed).state.read() == receipt


@pytest.mark.parametrize(
    "task,choice,pool",
    [
        ("FarmAmeriaLucky", "Giant", "normal"),
        ("FarmDimension", "Dimension", "dimension"),
        ("FarmEnergyDump", "Steel", "normal"),
    ],
)
def test_commission_scheduler_yields_to_front(scheduler, task, choice, pool):
    from sw_core.contracts import Screen

    cfg = scheduler.config
    assert not cfg.is_task_enabled(task)
    cfg.cross_set(task, "Scheduler", "Enable", True)
    cfg.cross_set(task, "Farming", "Target", choice)
    cfg.cross_set("General", "ResourcePolicy", "ForegroundReserve", 30)
    cfg.cross_set("General", "ResourcePolicy", "RefillOrder", ["Crystal", "Mail", "Friend"])
    dev = device_for()
    scheduler.__dict__["device"] = dev

    class Port:
        def read(self):
            return Screen(
                "ready",
                dict(
                    target=choice,
                    pool=pool,
                    highest=True,
                    cleared=True,
                    energy=150,
                    capacity=120,
                    luck=1,
                    price=9,
                    size=10,
                    checked=False,
                    floor="top",
                ),
            )

        def act(self, command, source, **params):
            if command == "start":
                return Screen(
                    "running",
                    dict(
                        target=choice, pool=pool, floor="top", size=10, done=1, energy=141, luck=1, progress=1
                    ),
                )
            assert command == "minimize"
            return Screen("idle", {})

    _stub_delay(scheduler, "IslandHarvest")
    cfg.cross_set("IslandHarvest", "Scheduler", "Enable", True)
    cfg.task_delay(target=getnow() + timedelta(seconds=2), task="IslandHarvest")
    dev.farm_port = Port()
    before = getnow()
    assert scheduler._task_loop() is True
    assert cfg.task == task
    assert cfg.policy().refill_order == ("Crystal", "Mail", "Friend") and cfg.policy().reserve == 30
    assert before + timedelta(minutes=1) <= cfg.Scheduler.NextRun <= getnow() + timedelta(minutes=1)
    ticket = scheduler.state.read().batch
    assert ticket.task == task and ticket.status == "running" and ticket.pre_energy == 150 and ticket.ticket
    assert scheduler._task_loop() is True and cfg.task == "IslandHarvest"
    assert scheduler.state.read().batch == ticket


def test_new_profile_keeps_every_game_task_off_and_hides_legacy_inputs(scheduler):
    cfg = scheduler.config
    index = cfg.mod.task_index_data()
    tasks = [
        key
        for key, model in index.items()
        if key
        not in {
            "Device",
            "General",
            "RestartDevice",
            "RestartGame",
            "_global_bind",
        }
    ]
    assert len(tasks) == 20
    assert not any(cfg.is_task_enabled(task) for task in tasks)
    assert cfg.cross_get("General", "GameDevice", "Serial") == "auto"
    assert cfg.cross_get("General", "GameDevice", "AdbPath") == ""
    assert cfg.cross_get("GuildMaze", "Maze", "ChestPolicy") == "manual"
    assert cfg.cross_get("ArenaNPC", "Rival", "MaxFights") == 0
    for field in ("SummonUnknown", "EnhanceRune"):
        assert cfg.cross_get("DailyMission", "Mission", field) is False
    for task in ("FarmAmeriaLucky", "FarmEnergyDump", "FarmDimension", "FarmDailyGap"):
        cfg.release()
        cfg.init_task(task)
        plan = cfg.Gap if task == "FarmDailyGap" else cfg.Farming
        assert not hasattr(plan, "SecondsPerRun")
        assert hasattr(plan, "Tail") == (task == "FarmAmeriaLucky")
