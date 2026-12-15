"""Phase 0 uses Alasio's complete scheduler with an inert device boundary."""

from alasio.base.timer import getnow
from alasio.config.alasio.group_proxy import GroupProxy
from alasio.config.entry.model import ModelConfigRef

from module.config._index.config_generated import ConfigGenerated
from module.config._index.task_entry import TaskEntryGenerated


class OfflineDevice:
    """Only scheduler notifications. No controller, captures or input API."""

    def on_task_switch(self):
        pass

    def on_idle(self):
        pass

    def backend_send_preview(self, force=False):
        pass

    def backend_send_preview_stop(self):
        pass

    def screenshot_deque_iter(self):
        return iter(())


class Config(ConfigGenerated):
    def wake_if_enabled(self, task):
        # task_call consults the worker's old snapshot. Also check the saved row
        # without releasing the caller's in-flight config or batch.
        ref = ModelConfigRef(task=[], group=[(task, "Scheduler")])
        saved = self.mod.config_read(self.config_name, ref)
        if saved.get(task, {}).get("Scheduler", {}).get("Enable") is not True:
            return False
        return self.task_call(task, force_call=False)

    def init_task(self, task=None):
        super().init_task(task)
        # 858eb2df preloads all Scheduler rows during queue selection. init_task
        # skips cached rows, leaving the public proxy absent or bound to an old task.
        row = self._dict_group.get((self.task, "Scheduler"))
        if row is not None:
            self.Scheduler = GroupProxy(_obj=row, _config=self, _task=self.task, _group="Scheduler")


class Scheduler(TaskEntryGenerated):
    def create_config(self):
        return Config(self.config_name)

    def create_device(self):
        return OfflineDevice()

    def _skip_first_tasks(self, pending_tasks, next_task):
        # Skipping an empty batch leaves the same future restart at the head forever.
        return bool(pending_tasks) and super()._skip_first_tasks(pending_tasks, next_task)

    def _wait_future(self, task, future):
        self.config.override(Optimization_WhenTaskQueueEmpty="stay_there")
        waiting = future > getnow()
        reached = super()._wait_future(task, future)
        if reached and waiting:
            # The host checks the deadline before its 5-second watcher. Re-select
            # after wake to handle last-second disables, delays and priority changes.
            self.config.release()
            self.config.init_task()
            pending, _, first = self.config.get_next_task()
            return bool(pending) and first.TaskName == task
        return reached
