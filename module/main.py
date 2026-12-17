"""Alasio lifecycle and domain exception mapping."""

import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from functools import partial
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
from msgspec.structs import asdict

from module.config._index.config_generated import ConfigGenerated
from module.config._index.task_entry import TaskEntryGenerated
from module.device import MaaDevice, device_help
from sw_core.boss import reserve
from sw_core.commission import Commission
from sw_core.contracts import CaptureError, LedgerError, Policy, Stuck, Takeover, UnknownPage
from sw_core.foreground import ExclusiveVisit, Visit, reserve_daily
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

    def purchase_guard(self):
        """Compare worker-bound settings with one fresh read, without rebinding the task."""
        task = self.task
        groups = [
            (task, key)
            for key, model in self.mod.task_index_data()[task].group.items()
            if key != "Scheduler" and model.task == task
        ]
        groups.extend([("General", "ResourcePolicy"), ("General", "GameDevice")])
        ref = ModelConfigRef(task=[], group=[*groups, (task, "Scheduler")])
        bound = {key: deepcopy(asdict(self._dict_group[key])) for key in groups if key in self._dict_group}

        def unchanged():
            if self.task != task or len(bound) != len(groups):
                return False
            saved = self.mod.config_read(self.config_name, ref)
            return saved.get(task, {}).get("Scheduler", {}).get("Enable") is True and all(
                saved.get(owner, {}).get(group) == settings for (owner, group), settings in bound.items()
            )

        return unchanged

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
        cfg.inspect_exclusive = self.inspect_exclusive
        return cfg

    def _connect_profile(self, store):
        cfg = self.config.GameDevice
        self.device = self.device.for_task(cfg.Serial, cfg.AdbPath, bind=partial(self._bind_profile, store))

    @contextmanager
    def _bind_profile(self, store, serial):
        # A confirmation must match a previously detected device change on this profile.
        key = "SWAS.DeviceBinding"
        pending = "SWAS.DeviceChoice"
        binding = hmac.digest(store.profile.encode(), serial.encode(), "sha256")
        confirm = self.config.GameDevice.DeviceChange == "KeepCurrent"
        if confirm:
            self.config.cross_set("General", "GameDevice", "DeviceChange", "ChooseProfile")
        try:
            table = AlasioKeyTable(self.config_name)
            with table.immediate_transaction() as cursor:
                saved = table.get_value(key, _cursor_=cursor)
                choice = table.get_value(pending, _cursor_=cursor)
                changed = saved is not None and saved != binding
                ask = changed and not (confirm and choice == binding)
                if choice or ask:
                    table.set_value(pending, binding if ask else b"", _cursor_=cursor)
            if ask:
                device_help("DeviceChange")
                raise Takeover("ChooseDeviceProfile")
            if saved != binding:
                ledger = store.read()
                ledger.require_reconciled()
                if ledger.batch:
                    raise Takeover("ResolveBatchBeforeDeviceChange")
            # Do not hold the SQLite writer lock during ADB connection or OCR loading.
            yield
            with table.immediate_transaction() as cursor:
                current = table.get_value(key, _cursor_=cursor)
                if current != saved:
                    raise Takeover("ChooseDeviceProfile")
                if current != binding:
                    table.set_value(key, binding, _cursor_=cursor)
        except (OSError, sqlite3.Error) as exc:
            raise LedgerError("ProfileUnavailable") from exc

    def _reserve(self, store, now):
        self._connect_profile(store)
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

    @staticmethod
    def _lease_due(state, task, now, *, foreground=False):
        """Yield without launching a second owner, even if no target is configured yet."""
        state.require_reconciled()
        active = state.batch
        if not active or active.task == task:
            return None
        if foreground and active.mode not in ("scout", "special"):
            # Visit re-verifies the minimized online ticket before allowing any input.
            return None
        if not active.task or active.ticket == state.last_ticket or active.started > now.timestamp():
            raise Takeover("UnconfirmedTicket")
        return now + timedelta(seconds=max(30, active.due - int(now.timestamp())))

    def inspect_front(self, domain, run, options):
        if not self.config.saved_enabled(self.config.task):
            self.config.task_stop()

        def visit():
            cfg, store, now = self.config, self.state, getnow()
            due = self._lease_due(store.read(), cfg.task, now, foreground=True)
            if due:
                return due, False
            self._reserve(store, now)
            ctx = Visit(
                self.device,
                domain,
                cfg.task,
                store,
                cfg.policy(),
                now,
                clock=getnow,
                authorize=cfg.purchase_guard(),
            )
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

    def inspect_exclusive(self, domain, run, options):
        if not self.config.saved_enabled(self.config.task):
            self.config.task_stop()

        def visit():
            cfg, store, now = self.config, self.state, getnow()
            due = self._lease_due(store.read(), cfg.task, now)
            if due:
                return due
            self._reserve(store, now)
            ctx = ExclusiveVisit(self.device, domain, cfg.task, store, cfg.policy(), now, clock=getnow)
            due = run(ctx, options)
            ctx.check()
            ctx.ledger.require_reconciled()
            ctx.panel.clean()
            if due.utcoffset() is None or due <= now:
                raise Takeover("InvalidCooldown")
            return due

        self.config.task_delay(target=self.execute(visit))
        self.config.task_stop()

    def inspect_farm(self, mode):
        if not self.config.saved_enabled(self.config.task):
            self.config.task_stop()

        def visit():
            cfg = self.config
            store = self.state
            now = getnow()
            snapshot = store.read()
            due = self._lease_due(snapshot, cfg.task, now)
            if due:
                return due, False
            if mode == "daily_gap":
                if not (snapshot.batch and snapshot.batch.task == cfg.task) and (
                    not snapshot.daily or not snapshot.daily.valid(now)
                ):
                    return now + timedelta(minutes=15), False
            ledger = self._reserve(store, now)
            spec = self.device.manifest.battle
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
                    60,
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
                choice.Tail if mode == "lucky" else "until_zero",
                choice.StopAt,
                choice.Limit,
                choice.Deadline,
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
            if str(exc) == "ManualMazeChest":
                labels = Path(__file__).parent / "config/front/front_i18n.json"
                logger.warning(json.loads(labels.read_bytes())["MazePlan"]["ChestPolicy"]["zh-CN"]["help"])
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

    def _ensure_device(self):
        """Connect ADB eagerly when the worker starts, unless running dev offline fixtures."""
        if self.device.runtime is not None or os.environ.get("SWAS_DEV_OFFLINE") == "1":
            return
        self.config.init_task()
        try:
            self._connect_profile(self.state)
            self.device.screenshot()
        except (Takeover, CaptureError, LedgerError) as exc:
            logger.critical(str(exc))
            self._save_error_log()
            raise SchedulerError from exc

    def _task_loop(self):
        self._ensure_device()
        return super()._task_loop()

    def _skip_first_tasks(self, pending_tasks, next_task):
        # Skipping an empty batch leaves the same future restart at the head forever.
        return bool(pending_tasks) and super()._skip_first_tasks(pending_tasks, next_task)

    def _wait_future(self, task, future):
        waiting = future > getnow()
        if waiting and task in ("RestartDevice", "RestartGame"):
            logger.warning("No gameplay tasks enabled; sleeping until a task card is enabled.")
            labels = Path(__file__).parent / "config/general/general_i18n.json"
            logger.warning(json.loads(labels.read_bytes())["GameDevice"]["_info"]["zh-CN"]["help"])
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
