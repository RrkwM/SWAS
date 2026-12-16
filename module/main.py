"""Alasio lifecycle and domain exception mapping. Startup never selects a controller."""

import secrets
import sqlite3
from datetime import timedelta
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
from sw_core.boss import reserve
from sw_core.commission import Commission
from sw_core.contracts import LedgerError, Policy, Stuck, Takeover, UnknownPage
from sw_core.foreground import Visit, reserve_daily
from sw_core.planning import Plan, gap_plan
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

    def saved_enabled(self, task):
        # task_call consults the worker's old snapshot. Also check the saved row
        # without releasing the caller's in-flight config or batch.
        ref = ModelConfigRef(task=[], group=[(task, "Scheduler")])
        saved = self.mod.config_read(self.config_name, ref)
        return saved.get(task, {}).get("Scheduler", {}).get("Enable") is True

    def wake_if_enabled(self, task):
        if not self.saved_enabled(task):
            return False
        if not self.is_task_enabled(task):
            # The player enabled it after the queue snapshot. Leave this worker's
            # pending edits alone, and let Alasio verify the fresh row itself.
            current = Config(self.config_name)
            try:
                return current.task_call(task, force_call=False)
            finally:
                current.release()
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
        cfg.inspect_front = self.inspect_front
        return cfg

    def _reserve(self, store, now):
        tasks = self.device.manifest.activities
        ref = ModelConfigRef(task=["WorldBoss", "GuildMaze"], group=[])
        saved = self.config.mod.config_read(self.config.config_name, ref)
        guild = saved["GuildMaze"]
        reserve(
            store,
            "WorldBoss",
            saved["WorldBoss"]["Scheduler"]["Enable"],
            now,
            tasks["boss"].catalog,
        )
        return reserve_daily(
            store,
            "GuildMaze",
            now,
            "lamps",
            ceiling=tasks["maze"].catalog["lamps"],
            limit=guild["Maze"]["DailyLamps"] if guild["Scheduler"]["Enable"] else 0,
            unit=guild["Maze"]["ReservePerLamp"],
        )

    def inspect_front(self, domain, run, options):
        if not self.config.saved_enabled(self.config.task):
            self.config.task_stop()

        def visit():
            cfg, store, now = self.config, self.state, getnow()
            self._reserve(store, now)
            ctx = Visit(self.device, domain, cfg.task, store, cfg.policy(), now, clock=getnow)
            due = run(ctx, options)
            ctx.check()
            ctx.ledger.require_reconciled()
            ctx.panel.clean()
            if due.utcoffset() is None:
                raise Takeover("MissingTimezone")
            snapshot = ctx.ledger.daily
            alert = (
                domain == "mission"
                and snapshot
                and snapshot.valid(getnow(), ctx.panel.catalog)
                and any(snapshot.rows[k].current < snapshot.rows[k].target for k in ("essence", "story"))
            )
            return due, alert

        due, alert = self.execute(visit)
        self.config.task_delay(target=due)
        if alert:
            self.config.wake_if_enabled("FarmDailyGap")
        self.config.task_stop()

    def inspect_farm(self, mode):
        if not self.config.saved_enabled(self.config.task):
            self.config.task_stop()

        def visit():
            cfg = self.config
            store = self.state
            now = getnow()
            if mode == "daily_gap":
                snapshot = store.read()
                snapshot.require_reconciled()
                if not (snapshot.batch and snapshot.batch.task == cfg.task) and (
                    not snapshot.daily or not snapshot.daily.valid(now)
                ):
                    return now + timedelta(minutes=15), False
            spec = self.device.manifest.battle
            ledger = self._reserve(store, now)
            batch = ledger.batch
            if batch is None and mode != "daily_gap":
                ledger.require_reconciled()
                target = spec.targets.get(cfg.Farming.Target)
                if target and target.observation_only:
                    logger.warning("Observation-only target selected. No farming input scheduled.")
                    return now + timedelta(minutes=15), False
            runner = Commission(self.device.farm_port, store, cfg.policy(), spec.catalog, clock=getnow)
            if mode == "daily_gap":
                choice = cfg.Gap
                order = [key.lower() for key in choice.GapOrder if getattr(choice, key) is True]
                plan = gap_plan(
                    cfg.task,
                    ledger,
                    now,
                    spec.targets,
                    order,
                    choice.StoryTarget,
                    choice.SecondsPerRun,
                    choice.Deadline,
                    mission=self.device.manifest.activities["mission"].catalog,
                )
                if not plan:
                    return now + timedelta(minutes=15), False
                due = runner.visit(plan, now)
                return due, store.read().last_ticket != ledger.last_ticket
            choice = cfg.Farming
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
            return runner.visit(plan, now), False

        due, rescan = self.execute(visit)
        self.config.task_delay(target=due)
        if rescan:
            self.config.wake_if_enabled("DailyMission")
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
        # The queue snapshot can predate edits made during the wait or task
        # switch. Rebind before the generated entry constructs any options.
        if self.config.task == task:
            self.config.release()
            self.config.init_task(task)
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
