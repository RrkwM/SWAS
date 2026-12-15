"""Alasio lifecycle and domain exception mapping. Startup never selects a controller."""

import secrets
import sqlite3
from pathlib import Path

from alasio.base.exception import GamePageUnknownError, GameStuckError, RequestHumanTakeover
from alasio.base.scheduler.scheduler import SchedulerError
from alasio.base.timer import getnow
from alasio.config.alasio.group_proxy import GroupProxy
from alasio.config.entry.model import ModelConfigRef
from alasio.config.table.key import AlasioKeyTable
from alasio.device.config import DeviceConfig
from alasio.ext import env
from alasio.logger import logger

from module.config._index.config_generated import ConfigGenerated
from module.config._index.task_entry import TaskEntryGenerated
from module.device import MaaDevice
from sw_core.commission import Commission
from sw_core.contracts import LedgerError, Policy, Stuck, Takeover, UnknownPage
from sw_core.planning import Plan
from sw_core.state import Ledger, StateStore


class Config(ConfigGenerated):
    def policy(self) -> Policy:
        p = self.ResourcePolicy
        return Policy(
            p.ManaPercent,
            p.AllowRefill,
            p.AllowCrystalRefill,
            p.CrystalRefillBudget,
            p.SellOwnBatch,
            p.ClearOnFull,
            p.AllowQualityWarning,
            p.HandleCommonPopups,
            tuple(p.RefillOrder),
            p.AllowMailRefill,
            p.AllowFriendRefill,
            p.CrystalRefillTier,
            p.FriendRefillBudget,
            p.ForegroundReserve,
        )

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
        cfg = Config(self.config_name)
        cfg.inspect_farm = self.inspect_farm
        return cfg

    def inspect_farm(self, mode):
        def visit():
            cfg = self.config
            choice = cfg.Farming
            spec = self.device.manifest.battle
            store = self.state
            batch = store.read().batch
            selected = batch.target if batch and batch.task == cfg.task else choice.Target
            target = spec.targets.get(selected)
            if not target:
                raise Takeover("MissingFarmTarget")
            plan = Plan(
                cfg.task,
                selected,
                mode,
                target.pool,
                target.loot,
                choice.BatchSize,
                choice.Tail,
                choice.StopAt,
                choice.Limit,
                choice.Deadline,
                choice.SecondsPerRun,
            )
            runner = Commission(self.device.farm_port, store, cfg.policy(), spec.catalog, clock=getnow)
            return runner.visit(plan, getnow())

        due = self.execute(visit)
        self.config.task_delay(target=due)
        self.config.task_stop()

    def create_device(self):
        return MaaDevice(DeviceConfig.from_config(self.config))

    @property
    def state(self):
        # A profile can be renamed while idle. A copied database must never adopt
        # another player's active receipt. Bind a random owner to the local file ID.
        table = AlasioKeyTable(self.config_name)
        root = Path(str(env.PROJECT_ROOT)) / "runtime"
        try:
            with table.immediate_transaction() as cursor:
                info = Path(str(table.config_file(self.config_name))).stat()
                if not info.st_ino:
                    raise LedgerError("UnstableProfile")
                identity = f"{info.st_dev}/{info.st_ino}"
                key = "SWAS.LedgerOwner"
                owner = table.get_value(key, _cursor_=cursor)
                if owner is None:
                    owner = secrets.token_bytes(32)
                    store = StateStore(root, identity, owner=owner)
                    store.save(Ledger(0, None, None, 0))
                    table.set_value(key, owner, _cursor_=cursor)
                if not isinstance(owner, bytes) or len(owner) != 32:
                    raise LedgerError("InvalidOwner")
                return StateStore(root, identity, owner=owner, require_existing=True)
        except (OSError, sqlite3.Error) as exc:
            raise LedgerError("ProfileUnavailable") from exc

    def execute(self, operation):
        try:
            self.state.read().require_reconciled()
            self.device.handle_common_popups = self.config.policy().handle_common_popups
            return operation()
        except UnknownPage as exc:
            raise GamePageUnknownError(str(exc)) from exc
        except Stuck as exc:
            raise GameStuckError(str(exc)) from exc
        except Takeover as exc:
            raise RequestHumanTakeover(str(exc)) from exc

    def _run_task(self, task):
        try:
            return super()._run_task(task)
        except SchedulerError as exc:
            # 858eb2df already saves other error paths but skips takeover evidence.
            if isinstance(exc.__context__, RequestHumanTakeover):
                self._save_error_log()
            raise

    def _skip_first_tasks(self, pending_tasks, next_task):
        # Skipping an empty batch leaves the same future restart at the head forever.
        return bool(pending_tasks) and super()._skip_first_tasks(pending_tasks, next_task)

    def _wait_future(self, task, future):
        waiting = future > getnow()
        try:
            guard = False
            if waiting:
                snapshot = self.state.read()
                snapshot.require_reconciled()
                guard = snapshot.protect_online
        except LedgerError as exc:
            logger.critical(str(exc))
            self._save_error_log()
            raise SchedulerError from exc
        if guard:
            self.config.override(Optimization_WhenTaskQueueEmpty="stay_there")
        try:
            reached = super()._wait_future(task, future)
        finally:
            if guard:
                self.config.override_clear()
        if reached and waiting:
            # The host checks the deadline before its 5-second watcher. Re-select
            # after wake to handle last-second disables, delays and priority changes.
            self.config.release()
            self.config.init_task()
            pending, _, first = self.config.get_next_task()
            return bool(pending) and first.TaskName == task
        return reached
