"""Checks against the installed Alasio scheduler. Each test owns a new, disposable database."""

from datetime import timedelta
from uuid import uuid4

import pytest
from alasio.backend.worker.bridge import BackendBridge
from alasio.base.exception import GameNotRunningError
from alasio.base.scheduler.scheduler import SchedulerError
from alasio.base.scheduler.task_record import (
    TaskRecord,
    TaskTooManyExecutionsError,
    TaskTooManyFailuresError,
)
from alasio.base.timer import getnow
from alasio.ext import env
from alasio.ext.path import PathStr

from module.main import OfflineDevice, Scheduler


@pytest.fixture
def scheduler(tmp_path, monkeypatch):
    monkeypatch.setattr(env, "PROJECT_ROOT", PathStr.new(str(tmp_path)))
    TaskRecord().clear()
    host = Scheduler("Test" + uuid4().hex[:10])
    assert isinstance(host.device, OfflineDevice)
    assert not host.config.is_task_enabled("ProbeAlpha")
    assert not host.config.is_task_enabled("ProbeBeta")
    host.config.cross_set("ProbeAlpha", "Scheduler", "Enable", True)
    # Both built-in restart entries are due at startup and must yield safely.
    assert host._task_loop() is False
    yield host
    host.config.release()
    TaskRecord().clear()


def test_priority_and_next_run(scheduler):
    """P0-06. Actual dispatch in DSL order, then a different ordering by deadline."""
    cfg = scheduler.config
    cfg.cross_set("ProbeBeta", "Scheduler", "Enable", True)
    pending, _, _ = cfg.get_next_task()
    assert [t.TaskName for t in pending] == ["ProbeAlpha", "ProbeBeta"]
    before = getnow()
    for name in ("ProbeAlpha", "ProbeBeta"):
        assert scheduler._task_loop() is True
        assert cfg.task == name
        assert before + timedelta(minutes=15) <= cfg.Scheduler.NextRun <= getnow() + timedelta(minutes=15)
    # Keep the lifecycle entries beyond the deadlines even when testing near midnight.
    for name in ("RestartDevice", "RestartGame"):
        cfg.task_delay(minute=60, task=name)
    cfg.task_delay(target=getnow() + timedelta(seconds=2), task="ProbeBeta")
    pending, waiting, first = cfg.get_next_task()
    assert not pending and first.TaskName == "ProbeBeta"
    assert waiting[1].TaskName == "ProbeAlpha"
    assert scheduler._task_loop() is True
    assert cfg.task == "ProbeBeta" and getnow() >= first.NextRun


def test_wake_respects_disable(scheduler):
    """P0-08. Verify the persisted row as well as the return value."""
    cfg = scheduler.config
    cfg.cross_set("ProbeBeta", "Scheduler", "Enable", True)
    cfg.cross_set("ProbeBeta", "Scheduler", "Enable", False)
    cfg.task_delay(minute=30, task="ProbeBeta")
    future = cfg.cross_get("ProbeBeta", "Scheduler", "NextRun")
    assert not cfg.wake_if_enabled("ProbeBeta")
    cfg.release()
    cfg.init_task()
    assert not cfg.is_task_enabled("ProbeBeta")
    assert cfg.cross_get("ProbeBeta", "Scheduler", "NextRun") == future
    cfg.cross_set("ProbeBeta", "Scheduler", "Enable", True)
    assert cfg.wake_if_enabled("ProbeBeta")
    assert cfg.cross_get("ProbeBeta", "Scheduler", "NextRun") <= getnow()


def test_wake_after_external_disable(scheduler):
    """A worker may still hold the previous snapshot when the user turns off a task."""
    cfg = scheduler.config
    cfg.cross_set("ProbeBeta", "Scheduler", "Enable", True)
    cfg.task_delay(minute=40, task="ProbeBeta")
    deadline = cfg.cross_get("ProbeBeta", "Scheduler", "NextRun")
    editor = Scheduler(scheduler.config_name).config
    editor.cross_set("ProbeBeta", "Scheduler", "Enable", False)
    assert cfg.is_task_enabled("ProbeBeta")
    assert not cfg.wake_if_enabled("ProbeBeta")
    check = Scheduler(scheduler.config_name).config
    assert not check.is_task_enabled("ProbeBeta")
    assert check.cross_get("ProbeBeta", "Scheduler", "NextRun") == deadline


def test_only_future_restarts_do_not_spin(scheduler):
    scheduler.config.cross_set("ProbeAlpha", "Scheduler", "Enable", False)
    host = Scheduler(scheduler.config_name)
    pending, waiting, first = host.config.get_next_task()
    assert not pending and len(waiting) == 2
    assert host._skip_first_tasks(pending, first) is False


@pytest.mark.parametrize("change", ["disable", "postpone", "higher_priority"])
def test_short_wait_revalidates_before_dispatch(scheduler, monkeypatch, change):
    """Commit a different selection from a second config during the first real wait tick."""
    cfg = scheduler.config
    cfg.cross_set("ProbeAlpha", "Scheduler", "Enable", False)
    cfg.cross_set("ProbeBeta", "Scheduler", "Enable", True)
    cfg.task_delay(target=getnow() + timedelta(seconds=2), task="ProbeBeta")
    editor = Scheduler(scheduler.config_name).config
    stop = BackendBridge().scheduler_stopping
    wait = stop.wait
    edited = False

    def update(timeout):
        nonlocal edited
        if not edited:
            edited = True
            if change == "disable":
                editor.cross_set("ProbeBeta", "Scheduler", "Enable", False)
            elif change == "postpone":
                editor.task_delay(minute=60, task="ProbeBeta")
            else:
                editor.cross_set("ProbeAlpha", "Scheduler", "Enable", True)
        return wait(timeout)

    monkeypatch.setattr(stop, "wait", update)
    monkeypatch.setattr(scheduler, "ProbeBeta", lambda: pytest.fail("stale dispatch"))
    assert scheduler._task_loop() is False
    assert edited


@pytest.mark.parametrize("failure", [True, False], ids=["failures", "frequency"])
def test_circuit_breaker(scheduler, failure, monkeypatch):
    """P0-09. Inject at the task entry and keep the host exception handling intact."""

    def injected():
        if failure:
            raise GameNotRunningError("offline injection")
        # No delay simulates a task that forgets to yield.

    monkeypatch.setattr(scheduler, "ProbeAlpha", injected)
    limit = 3 if failure else 4
    kind = TaskTooManyFailuresError if failure else TaskTooManyExecutionsError
    for _ in range(limit - 1):
        assert scheduler._task_loop() is True
        assert scheduler.config.task == "ProbeAlpha"
        if failure:
            # The real error handler inserts RestartGame. Its offline entry only delays itself.
            assert scheduler._task_loop() is True
            assert scheduler.config.task == "RestartGame"
    with pytest.raises(SchedulerError) as exc:
        scheduler._task_loop()
    cause = exc.value.__context__
    assert isinstance(cause, kind)
    assert cause.task == "ProbeAlpha" and cause.actual == limit
