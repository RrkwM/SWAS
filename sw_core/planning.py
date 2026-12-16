"""Pure admission check for a fresh repeat-battle preparation frame."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sw_core.contracts import Policy, Screen, Takeover
from sw_core.state import Ledger, Totals


@dataclass(frozen=True)
class Plan:
    task: str
    target: str
    mode: Literal["lucky", "dimension", "dump", "daily_gap"]
    pool: str = "normal"
    loot: str = "rune"
    size: int = 10
    tail: str = "until_zero"
    stop: str = "empty"
    limit: int = 0
    deadline: str = ""
    seconds: int = 60
    snapshot_at: int = 0
    prior: int = 0


# The native checkbox has two states. Never infer the selected size from affordability.
BATCH_SIZES = (10, 30)


def confirmed_online(ledger: Ledger, now: datetime) -> bool:
    """Both foreground visits and repeat patrols require the original positive start evidence."""
    batch = ledger.batch
    if not batch or now.utcoffset() is None:
        return False
    if batch.mission_row:
        if (
            batch.mission_row not in ("essence", "story")
            or batch.loot != batch.mission_row
            or batch.size != 10
            or batch.prior != 0
            or batch.pool != "normal"
            or (batch.loot == "essence" and batch.pre_luck is None)
            or not 0 < batch.snapshot_at <= batch.started <= now.timestamp()
            or datetime.fromtimestamp(batch.snapshot_at, now.tzinfo).date()
            != datetime.fromtimestamp(batch.started, now.tzinfo).date()
        ):
            return False
    elif batch.prior or batch.snapshot_at or batch.loot == "story":
        return False
    return (
        batch.mode == "online"
        and batch.status == "running"
        and all(s.strip() for s in (batch.ticket, batch.task, batch.target, batch.floor, batch.loot))
        and batch.ticket != ledger.last_ticket
        and batch.pre_energy is not None
        and batch.pre_energy >= batch.cost > 0
        and batch.pre_capacity is not None
        and batch.pre_capacity > 0
        and batch.size in BATCH_SIZES
        and 0 <= batch.progress <= batch.size
        and 0 <= batch.min_wins <= batch.max_wins <= max(0, batch.progress - 1)
        and batch.wins is None
        and not batch.sale_done
        and 0 < batch.started <= batch.observed_at <= int(now.timestamp())
        and batch.due > batch.observed_at
    )


def _count(value: int, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise Takeover("InvalidCount")
    return value


def _validate(plan: Plan):
    if (
        not isinstance(plan.task, str)
        or not plan.task.strip()
        or plan.mode not in ("lucky", "dimension", "dump", "daily_gap")
        or plan.pool != ("dimension" if plan.mode == "dimension" else "normal")
        or not isinstance(plan.target, str)
        or not plan.target.strip()
        or plan.loot not in ("rune", "artifact", "stone", "essence", "awakening", "story")
        or (plan.loot == "awakening" and plan.pool != "dimension")
        or _count(plan.size) not in ((1, 10) if plan.mode == "daily_gap" else BATCH_SIZES)
        or (plan.loot == "story" and plan.mode != "daily_gap")
        or (
            plan.mode == "daily_gap"
            and (
                plan.loot not in ("essence", "story")
                or not _count(plan.snapshot_at, 1)
                or plan.stop != "empty"
                or _count(plan.prior) >= 10
            )
        )
        or plan.tail not in ("until_zero", "strict_full_round")
        or plan.stop not in ("empty", "rounds", "energy", "budget")
        or (plan.stop == "budget" and plan.pool != "normal")
    ):
        raise Takeover("InvalidPlan")
    _count(plan.limit)
    _count(plan.seconds, 1)


def _expired(plan: Plan, now: datetime) -> bool:
    """Compare local wall time each day. An omitted deadline leaves all hours open."""
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise Takeover("MissingTimezone")
    value = plan.deadline
    if value == "":
        return False
    if not (
        isinstance(value, str)
        and len(value) == 5
        and value[2] == ":"
        and value.isascii()
        and value[:2].isdigit()
        and value[3:].isdigit()
    ):
        raise Takeover("InvalidDeadline")
    hour, minute = int(value[:2]), int(value[3:])
    if hour >= 24 or minute >= 60:
        raise Takeover("InvalidDeadline")
    return (now.hour, now.minute) >= (hour, minute)


def _reached(plan: Plan, ledger: Ledger, policy: Policy, cost: int, now: datetime) -> bool:
    # A deadline bounds new starts. An existing ticket must still be reconciled.
    if _expired(plan, now):
        return True
    totals = ledger.totals.get(plan.task, Totals()) if ledger.day == now.date().isoformat() else Totals()
    if plan.stop == "rounds":
        return _count(totals.batches) >= plan.limit
    if plan.stop == "energy":
        return _count(totals.energy) + cost > plan.limit
    if plan.stop == "budget":
        return _count(ledger.crystal_refill_spent) >= _count(policy.crystal_budget)
    return False


def decide(plan: Plan, screen: Screen, ledger: Ledger, policy: Policy, now: datetime) -> str:
    """Evaluate once. After a toggle or refill, the caller must read a fresh quote."""
    _validate(plan)
    ledger.require_reconciled()
    if ledger.batch is not None or screen.kind != "ready":
        raise Takeover("NotReady")
    screen.require(target=plan.target, pool=plan.pool, highest=True, cleared=True)
    floor = screen.fields.get("floor")
    if not isinstance(floor, str) or not floor.strip():
        raise Takeover("UnverifiedFloor")
    if "loot" in screen.fields:
        screen.require(loot=plan.loot)
    size = screen.number("size")
    if plan.mode == "daily_gap":
        require_gap(plan, ledger, now)
    if plan.size == 1:
        screen.require(size=1)
    elif size not in BATCH_SIZES or screen.flag("checked") != (size == BATCH_SIZES[1]):
        raise Takeover("InconsistentBatchSize")

    # Overflow is legitimate. Capacity is an observation, never an upper bound on balance.
    screen.number("capacity", 1)
    energy = screen.number("energy")
    cost = screen.number("price", 1) * plan.size
    if plan.mode == "dump":
        # Zero is a valid balance. A missing meter cannot authorize a
        # refill or a start that would skip the subsequent reconciliation.
        screen.number("luck")
    if plan.mode == "lucky":
        if "lucky_eligible" in screen.fields:
            screen.require(lucky_eligible=True)
        luck = screen.number("luck")
        if not luck or (plan.tail == "strict_full_round" and luck < cost):
            return "done"
    if plan.loot == "awakening" or (plan.pool == "dimension" and "awakening" in screen.fields):
        percentage = screen.number("awakening")
        if percentage > 100:
            raise Takeover("InvalidPercentage")
        if percentage == 100:
            return "done"

    if _reached(plan, ledger, policy, cost, now):
        return "done"
    if plan.pool == "normal":
        energy -= _count(policy.reserve) + sum(_count(amount) for amount in ledger.foreground.values())
    if energy < cost:
        if plan.pool == "dimension" or policy.refill is not True:
            return "done"
        if plan.mode == "daily_gap" or (plan.mode == "dump" and plan.stop == "empty"):
            return "done"
    if size != plan.size:
        return "toggle"
    return "refill" if energy < cost else "start"


def _prior(ledger, task, key, now):
    snapshot = ledger.daily
    row = snapshot.rows[key]
    receipt = ledger.receipts.get(task, {}).get(key)
    if not receipt:
        return row.current
    if receipt.day > snapshot.day or receipt.observed_at > int(now.timestamp()):
        raise Takeover("InvalidClock")
    if receipt.day != snapshot.day:
        return row.current
    total = _count(receipt.values.get("credited"))
    if (
        receipt.status != "settled"
        or total > row.target
        or _count(receipt.values.get("prior")) + _count(receipt.values.get("wins")) != total
        or not 0 < _count(receipt.values.get("observed")) <= receipt.observed_at
    ):
        raise Takeover("InvalidGapReceipt")
    return max(row.current, total)


def require_gap(plan: Plan, ledger: Ledger, now: datetime):
    snapshot = ledger.daily
    if not snapshot or not snapshot.valid(now) or snapshot.observed_at != plan.snapshot_at:
        raise Takeover("StaleGap")
    row = snapshot.rows.get(plan.loot)
    if not row or row.claimed or row.target != 10 or (plan.loot == "essence" and row.dungeon != plan.target):
        raise Takeover("UnverifiedGap")
    prior = _prior(ledger, plan.task, plan.loot, now)
    if plan.prior != prior or plan.size > row.target - prior:
        raise Takeover("ExcessDailyRuns")


def gap_plan(task, ledger, now, targets, order, story, seconds, deadline, *, mission):
    """A patrol can finish an old ticket even when today's configuration or scan has changed."""
    if batch := ledger.batch:
        if batch.task != task:
            return None
        target = targets.get(batch.target)
        if (
            not target
            or target.pool != batch.pool
            or batch.pool != "normal"
            or target.loot != batch.loot
            or batch.loot != batch.mission_row
            or not 0 < batch.snapshot_at <= batch.started
        ):
            raise Takeover("UnverifiedGapTicket")
        return Plan(
            task,
            batch.target,
            "daily_gap",
            pool=batch.pool,
            loot=batch.loot,
            size=batch.size,
            seconds=seconds,
            deadline=deadline,
            snapshot_at=batch.snapshot_at,
            prior=batch.prior,
        )
    snapshot = ledger.daily
    if not snapshot or not snapshot.valid(now, mission):
        return None
    if len(set(order)) != len(order) or set(order) - {"essence", "story"}:
        raise Takeover("UnexpectedGapOrder")
    for key in order:
        row = snapshot.rows.get(key)
        if row is None or row.target != 10:
            raise Takeover("UnverifiedGap")
        prior = _prior(ledger, task, key, now)
        if row.claimed or prior >= row.target:
            continue
        selected = row.dungeon if key == "essence" else story
        target = targets.get(selected)
        if not target or target.loot != key or target.pool != "normal":
            raise Takeover("MissingDailyTarget")
        size = 10 if row.target - prior == 10 else 1
        plan = Plan(
            task,
            selected,
            "daily_gap",
            loot=key,
            size=size,
            deadline=deadline,
            seconds=seconds,
            snapshot_at=snapshot.observed_at,
            prior=prior,
        )
        _validate(plan)
        require_gap(plan, ledger, now)
        return plan
    return None
