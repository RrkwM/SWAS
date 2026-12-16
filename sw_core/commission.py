"""One bounded visit to the game's exclusive background lane."""

import secrets
from dataclasses import replace as configure
from datetime import datetime, timedelta

from msgspec.structs import replace

from sw_core.contracts import BattlePort, Policy, Screen, Takeover, verify_energy
from sw_core.planning import Plan, _expired, _reached, _validate, confirmed_online, decide, require_gap
from sw_core.services import Services
from sw_core.state import Batch, Ledger, Receipt, StateStore, Totals

RECHECK = timedelta(minutes=15)
NEXT_VISIT = timedelta(seconds=30)


def _same_batch(frame: Screen, batch: Batch) -> int:
    frame.require(target=batch.target, floor=batch.floor, size=batch.size, pool=batch.pool)
    for key, value in (("loot", batch.loot), ("price", batch.cost), ("capacity", batch.pre_capacity)):
        if key in frame.fields:
            frame.require(**{key: value})
    done = frame.number("done")
    if "progress" in frame.fields:
        frame.require(progress=done)
    if not batch.progress <= done <= batch.size:
        raise Takeover("InvalidProgress")
    return done


def _result(frame: Screen, batch: Batch) -> tuple[int, int]:
    done = _same_batch(frame, batch)
    failed = frame.number("failed")
    if frame.kind != "result" or not done or frame.number("progress") != done or failed > done:
        raise Takeover("UnverifiedCounts")
    reason = frame.fields.get("reason")
    if done < batch.size and not (reason == "full" or (reason == "defeat" and failed)):
        raise Takeover("UnverifiedEarlyEnd")
    return done, done - failed


def _gap_balance(ledger, batch, frame, drop):
    """A long run can include regeneration, drops and confirmed grants.

    The first debit was checked exactly. Here reject contradictions without
    treating net balance as the attempt counter or inventing a per-run refund.
    """
    frame.require(capacity=batch.pre_capacity)
    energy = frame.number("energy")
    attempts = max(1, _same_batch(frame, batch))
    available = batch.pre_energy - ledger.front_spent
    minimum = available - attempts * batch.cost
    # Regeneration may reach capacity before a drop. After that point each
    # further fight adds at most the excess of its drop over the ticket price.
    ceiling = max(
        minimum + attempts * drop, batch.pre_capacity + drop + (attempts - 1) * max(0, drop - batch.cost)
    )
    if energy < minimum or (not ledger.possible_credit and energy > ceiling):
        raise Takeover("UnexplainedDailyEnergy")


def _today(ledger: Ledger, now: datetime) -> Ledger:
    day = now.date().isoformat()
    if ledger.day > day:
        raise Takeover("InvalidClock")
    if ledger.day != day:
        return replace(ledger, day=day, last_luck=None, totals={})
    return ledger


def _timestamp(seconds: int, now: datetime) -> datetime:
    try:
        return datetime.fromtimestamp(seconds, tz=now.tzinfo)
    except (ValueError, OSError, OverflowError) as exc:
        raise Takeover("InvalidEstimate") from exc


def _luck(ledger: Ledger, batch: Batch, frame: Screen, now: datetime, wins=None):
    # A running numerator includes the current fight. Persist the feasible win
    # interval because reaching zero loses information about subsequent defeats.
    resolved = frame.number("done") if wins is not None else max(0, frame.number("done") - 1)
    previous = max(0, batch.progress - 1)
    if not batch.min_wins <= batch.max_wins <= previous:
        raise Takeover("InvalidWinHistory")
    observed = ledger.last_luck if batch.pre_luck is None else frame.number("luck")
    same_day = _timestamp(batch.started, now).date() == now.date()
    candidates = set()
    for prior in range(batch.min_wins, batch.max_wins + 1):
        for added in range(resolved - previous + 1):
            count = prior + added
            if wins is not None and count != wins:
                continue
            if batch.pre_luck is not None:
                if same_day and observed != max(0, batch.pre_luck - count * batch.cost):
                    continue
                if ledger.last_luck is not None and observed != max(0, ledger.last_luck - added * batch.cost):
                    continue
            candidates.add(count)
    if not candidates:
        raise Takeover("UnverifiedLuck")
    return observed, min(candidates), max(candidates)


class Commission:
    """The host schedules our returned deadline. Only the client runs between calls."""

    def __init__(self, port: BattlePort, store: StateStore, policy: Policy, catalog: dict, *, clock=None):
        self.port = port
        self.store = store
        self.policy = policy
        self.services = Services(port, store, policy, catalog)
        self.clock = clock

    def _act(self, ledger: Ledger, command: str, source: Screen, **params) -> Screen:
        ledger.require_reconciled()
        if self.store.read().revision != ledger.revision:
            raise Takeover("StaleVisit")
        return self.port.act(command, source, **params)

    def _exit(self, ledger: Ledger, source: Screen, command: str = "leave"):
        if self._act(ledger, command, source).kind != "idle":
            raise Takeover("UnconfirmedExit")

    def _close_reward(self, ledger: Ledger, source: Screen, command: str):
        # A permit lives only on this stack, never in a resumed settlement.
        def admit():
            if self.store.read() != ledger:
                raise Takeover("StaleReceipt")
            return True

        if self._act(ledger, command, source, admit=admit).kind != "idle":
            raise Takeover("UnconfirmedExit")
        admit()

    def visit(self, plan: Plan, now: datetime) -> datetime:
        if now.utcoffset() is None:
            raise Takeover("MissingTimezone")
        reset = getattr(self.port, "reset_visit", None)
        if reset:
            reset()
        stamp = int(now.timestamp())
        ledger = self.store.read()
        ledger.require_reconciled()
        batch = ledger.batch
        if batch is not None:
            # Never navigate on behalf of a second exclusive task.
            if batch.mode in ("scout", "special") or (batch.task and batch.task != plan.task):
                return _timestamp(batch.due, now) if batch.due > stamp else now + RECHECK
            # A crash between intent and positive acknowledgement cannot authorize a retry.
            if (
                not confirmed_online(ledger, now)
                or (plan.mode in ("lucky", "dump") and batch.pre_luck is None)
                or (plan.mode == "daily_gap") != bool(batch.mission_row)
                or (
                    batch.mission_row
                    and (
                        batch.target != plan.target
                        or batch.loot != plan.loot
                        or batch.snapshot_at != plan.snapshot_at
                    )
                )
            ):
                peek = getattr(self.port, "peek", None)
                if peek:
                    peek()
                raise Takeover("UnconfirmedTicket")
            # Opening the repeat panel ends the preceding foreground handoff.
            # Do this before any navigation, including a read that might fail.
            if batch.minimized:
                batch = replace(batch, minimized=False)
                ledger = self.store.save(replace(ledger, batch=batch))
            frame = self.port.read()
            if self.clock:
                observed = self.clock()
                if observed.utcoffset() is None or observed < now:
                    raise Takeover("InvalidClock")
                now = observed
            ledger = _today(ledger, now)
            if batch.mission_row and frame.kind in {"result", "running"}:
                _gap_balance(ledger, batch, frame, self.services.catalog["max_energy_drop"])
            if (
                frame.kind in {"result", "running"}
                and int(now.timestamp()) == batch.observed_at
                and frame.number("done") > batch.progress + 1
            ):
                raise Takeover("InvalidProgressTime")
            if frame.kind == "result":
                return self._settle(ledger, batch, frame, now)
            return self._delegate(ledger, batch, frame, now, plan.seconds)

        _validate(plan)
        if plan.mode == "daily_gap":
            require_gap(plan, ledger, now)
        today = _today(ledger, now)
        if today is not ledger:
            ledger = self.store.save(today) if ledger.day else today
        if _reached(plan, ledger, self.policy, plan.size, now):
            return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

        checked = now

        def current_time():
            nonlocal checked
            moment = self.clock() if self.clock else now
            if (
                moment.utcoffset() is None
                or moment < checked
                or moment.date() != now.date()
                or _expired(plan, moment)
            ):
                raise Takeover("ReinspectBeforeCommit")
            checked = moment
            return moment

        frame = self.port.read()
        if frame.kind == "full":
            raise Takeover("UnownedInterception")
        if frame.kind == "panel":
            frame = self._act(
                ledger, "prepare_single" if plan.size == 1 else "prepare", frame, target=plan.target
            )
            if frame.kind == "full":
                return self._clear(frame, current_time(), ledger.revision)
        if frame.kind != "ready":
            raise Takeover("UnownedBattle")
        decision = decide(plan, frame, ledger, self.policy, now)
        if decision == "toggle":
            switched = self._act(ledger, "toggle", frame)
            switched.require(size=plan.size, price=frame.number("price"), floor=frame.fields["floor"])
            frame = switched
            decision = decide(plan, frame, ledger, self.policy, now)
        if decision == "done":
            self._exit(ledger, frame, "leave_single" if plan.size == 1 else "leave")
            cost = frame.number("price") * plan.size
            if _reached(plan, ledger, self.policy, cost, now) or (
                plan.mode == "lucky" and frame.number("luck") == 0
            ):
                return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            return now + RECHECK
        if decision == "refill":
            funded = self.services.refill(
                frame,
                before_payment=current_time,
                final_budget=plan.stop == "budget",
                revision=ledger.revision,
            )
            current = self.port.read()
            current.require(size=plan.size, price=frame.number("price"), floor=frame.fields["floor"])
            latest = self.store.read()
            # The last exact-budget purchase funds just this verified batch.
            # Do not carry an implicit credit across later visits or config edits.
            if (
                plan.stop == "budget"
                and funded
                and latest.crystal_refill_spent == self.policy.crystal_budget
                and latest.crystal_refill_spent > ledger.crystal_refill_spent
            ):
                decision = decide(configure(plan, stop="empty"), current, latest, self.policy, now)
                frame, ledger = current, latest
            else:
                decide(plan, current, latest, self.policy, now)
                self._exit(latest, current)
                return now + (NEXT_VISIT if funded else RECHECK)
        if decision != "start":
            raise Takeover("UnexpectedDecision")

        luck = frame.number("luck") if plan.pool == "normal" and plan.loot != "story" else None
        now = current_time()
        if plan.mode == "daily_gap":
            require_gap(plan, ledger, now)
        stamp = int(now.timestamp())
        intent = Batch(
            secrets.token_hex(16),
            "single" if plan.size == 1 else "online",
            "starting",
            task=plan.task,
            target=plan.target,
            floor=frame.fields["floor"],
            pool=plan.pool,
            loot=plan.loot,
            size=plan.size,
            cost=frame.number("price", 1),
            started=stamp,
            pre_luck=luck,
            pre_energy=frame.number("energy"),
            pre_capacity=frame.number("capacity", 1),
            mission_row=plan.loot if plan.mode == "daily_gap" else "",
            prior=plan.prior,
            snapshot_at=plan.snapshot_at,
        )
        last_luck = ledger.last_luck if plan.pool == "dimension" else luck
        ledger = self.store.save(
            replace(ledger, batch=intent, day=now.date().isoformat(), last_luck=last_luck)
        )

        def admit():
            # Maa can wait for a source scene after this intent was saved.
            # Resolve both the clock and the ledger again on the input frame.
            if self.store.read() != ledger:
                raise Takeover("StaleVisit")
            current_time()
            return True

        admit()
        if plan.size == 1:
            return self._single(ledger, intent, frame, now, admit)
        active = self._act(ledger, "start", frame, admit=admit)
        if active.kind == "full":
            # Only a full interception returned directly by this start is eligible.
            active.require(inventory="rune")
            if "started" in active.fields:
                active.require(started=False)
            ledger = self.store.save(replace(ledger, batch=None))
            return self._clear(active, current_time(), ledger.revision)
        if active.kind != "running" or _same_batch(active, intent) > 1:
            raise Takeover("UnverifiedStart")
        verify_energy(intent.pre_energy, intent.pre_capacity, -intent.cost, active.number("energy"))
        if "capacity" in active.fields:
            active.require(capacity=intent.pre_capacity)
        observed = self.clock() if self.clock else checked
        if observed.utcoffset() is None or observed < checked:
            raise Takeover("InvalidClock")
        return self._delegate(
            _today(ledger, observed), replace(intent, status="running"), active, observed, plan.seconds
        )

    def _clear(self, frame: Screen, now: datetime, revision: int) -> datetime:
        bag = self.services.clear(frame, revision=revision)
        if bag.kind != "bag":
            raise Takeover("UnverifiedBag")
        self._exit(self.store.read(), bag)
        return now + NEXT_VISIT

    @staticmethod
    def _timing(ledger, batch, now, sample=0):
        """Learn per profile, task, dungeon and floor without changing daily counters."""
        key = f"pace/{batch.target}/{batch.floor}"
        group = ledger.receipts.get(batch.task, {})
        prior = group.get(key)
        previous = prior.values.get("seconds", 0) if prior else 0
        if not 1 <= previous <= 3600:
            previous = 0
        if not 1 <= sample <= 3600:
            return previous, ledger
        measured = Receipt(
            now.date().isoformat(), int(now.timestamp()), "measured", values={"seconds": sample}
        )
        receipts = {**ledger.receipts, batch.task: {**group, key: measured}}
        return sample, replace(ledger, receipts=receipts)

    def _delegate(self, ledger: Ledger, batch: Batch, frame: Screen, now: datetime, seconds: int) -> datetime:
        if frame.kind != "running":
            raise Takeover("MissingBattle")
        progress = _same_batch(frame, batch)
        if max(1, progress) < ledger.paid_floor:
            raise Takeover("MissingPaidEntries")
        if "sold" in frame.fields:
            frame.require(sold=False)
        luck, minimum, maximum = _luck(ledger, batch, frame, now)
        stamp = int(now.timestamp())
        # The numerator can include the current unfinished fight, even at N/N.
        sample = 0
        if "seconds" in frame.fields:
            sample = frame.number("seconds", 1)
        elif progress > 1 and stamp > batch.started:
            sample = max(1, (stamp - batch.started) // (progress - 1))
        learned, ledger = self._timing(ledger, batch, now, sample)
        seconds = learned or seconds
        if type(seconds) is not int or seconds <= 0:
            raise Takeover("InvalidEstimate")
        # With no measurements, inspect after one estimated fight. Waiting for the
        # whole batch would teach us only our own timer on teams faster than 60 s.
        remaining = batch.size - max(1, progress) + 1
        due = stamp + (remaining if learned else 1) * seconds
        target = _timestamp(due, now)
        active = self.store.save(
            replace(
                ledger,
                last_luck=luck,
                batch=replace(
                    batch, progress=progress, due=due, observed_at=stamp, min_wins=minimum, max_wins=maximum
                ),
            )
        )
        self._exit(active, frame, "minimize")
        self.store.save(replace(active, batch=replace(active.batch, minimized=True)))
        return target

    def _settle(self, ledger: Ledger, batch: Batch, frame: Screen, now: datetime) -> datetime:
        done, wins = _result(frame, batch)
        if done < ledger.paid_floor:
            raise Takeover("MissingPaidEntries")
        if frame.flag("sold"):
            raise Takeover("AlreadySold")
        luck, _, _ = _luck(ledger, batch, frame, now, wins)

        # Persist reconciled quantities before opening any sale UI. A failed close
        # leaves a settling ticket for inspection, never a second sale opportunity.
        settling = replace(
            batch, status="settling", progress=done, wins=wins, observed_at=int(now.timestamp())
        )
        reserved = self.store.save(replace(ledger, batch=settling))
        receipt, latest = self.services.settle(frame, batch.ticket, revision=reserved.revision)
        latest.require_reconciled()
        if latest != self.store.read() or latest.last_ticket == batch.ticket:
            raise Takeover("StaleReceipt")
        if latest.batch != replace(settling, sale_done=receipt.flag("sold")) or _result(
            receipt, settling
        ) != (done, wins):
            raise Takeover("StaleReceipt")
        if batch.pre_luck is not None:
            receipt.require(luck=luck)

        self._close_reward(latest, receipt, "close_result")
        # Polling a finished batch gives an upper bound. Never replace measured
        # progress with a late wake-up or learn after a long offline interruption.
        learned, _ = self._timing(latest, batch, now)
        if not learned and done and int(now.timestamp()) <= batch.due + int(NEXT_VISIT.total_seconds()):
            _, latest = self._timing(latest, batch, now, (int(now.timestamp()) - batch.started) // done)
        totals = latest.totals.get(batch.task, Totals())
        updated = Totals(totals.batches + 1, totals.wins + wins, totals.energy + done * batch.cost)
        self.store.save(
            replace(
                latest,
                batch=None,
                paid_floor=0,
                front_spent=0,
                possible_credit=False,
                last_ticket=batch.ticket,
                last_luck=luck,
                totals={**latest.totals, batch.task: updated},
                **self._credit(latest, batch, wins, now),
            )
        )
        return now + NEXT_VISIT

    def _single(self, ledger, intent, ready, now, admit):
        # No repeat toggle or guessed N/10 stop. One normal battle, under the same
        # exclusive slot until a matching result and verified return to the map.
        result = self._act(ledger, "start_single", ready, admit=admit)
        if result.kind != "single_result" or _same_batch(result, intent) != 1:
            raise Takeover("UnverifiedSingle")
        result.require(won=True)
        marked = replace(intent, status="settling", progress=1, wins=1)
        ledger = self.store.save(replace(ledger, batch=marked))
        self._close_reward(ledger, result, "close_single")
        # The victory animation carries no balance. Reopen the shared idle panel
        # after returning to the map, without starting another battle.
        check = self.port.read()
        if check.kind != "panel":
            raise Takeover("UnconfirmedSingleReturn")
        check.require(pool=intent.pool, capacity=intent.pre_capacity)
        # A victory has already been observed. The returned wallet includes
        # monster drops as well as a possible recovery tick after paying.
        minimum = intent.pre_energy - intent.cost
        maximum = minimum + self.services.catalog["max_energy_drop"] + int(minimum < intent.pre_capacity)
        if not minimum <= check.number("energy") <= maximum:
            raise Takeover("UnverifiedEnergy")
        self._exit(ledger, check)
        after = self.clock() if self.clock else now
        if after.utcoffset() is None or after < now:
            raise Takeover("InvalidClock")
        if intent.pre_luck is not None and now.date() == after.date():
            check.require(luck=max(0, intent.pre_luck - intent.cost))
        ledger = _today(ledger, after)
        total = ledger.totals.get(intent.task, Totals())
        updated = Totals(total.batches + 1, total.wins + 1, total.energy + intent.cost)
        self.store.save(
            replace(
                ledger,
                batch=None,
                last_ticket=intent.ticket,
                last_luck=None,
                totals={**ledger.totals, intent.task: updated},
                **self._credit(ledger, intent, 1, after),
            )
        )
        return after + NEXT_VISIT

    @staticmethod
    def _credit(ledger, batch, wins, now):
        if not batch.mission_row:
            return {}
        if _timestamp(batch.started, now).date() != now.date():
            # A cross-reset victory cannot be assigned to either day's list by inference.
            previous = ledger.daily or ledger.daily_floor
            today = now.date().isoformat()
            return dict(daily=None, daily_floor=previous if previous and previous.day == today else None)
        if batch.prior + wins > 10 or batch.mission_row != batch.loot:
            raise Takeover("ExcessDailyRuns")
        entry = Receipt(
            now.date().isoformat(),
            int(now.timestamp()),
            "settled",
            values={
                "observed": batch.snapshot_at,
                "prior": batch.prior,
                "credited": batch.prior + wins,
                "wins": wins,
            },
        )
        group = {**ledger.receipts.get(batch.task, {}), batch.mission_row: entry}
        return dict(receipts={**ledger.receipts, batch.task: group})
