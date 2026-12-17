"""Short foreground visits. Only the host owns task scheduling and device lifetime."""

import secrets
from datetime import datetime, timedelta

from msgspec.structs import replace

from sw_core.contracts import LedgerError, Policy, Takeover, UnknownPage, verify_energy
from sw_core.navigation import NavService
from sw_core.planning import confirmed_online
from sw_core.resources import Workflow
from sw_core.state import Receipt, StateStore


def allocation(ledger, task, amount):
    balances = ledger.foreground.copy()
    if amount:
        balances[task] = amount
    else:
        balances.pop(task, None)
    return balances


def reserve_daily(store: StateStore, task, now, item, *, ceiling, limit, unit):
    """Use the last observed remaining tickets. Include the player's own consumption in the limit."""
    state = store.read()
    state.require_reconciled()
    if (
        now.utcoffset() is None
        or any(type(n) is not int for n in (ceiling, limit, unit))
        or not 0 <= limit <= ceiling
        or unit < 0
    ):
        raise Takeover("InvalidReservation")
    receipt = state.receipts.get(task, {}).get(item)
    day = now.date().isoformat()
    if state.day > day or (receipt and (receipt.day > day or receipt.observed_at > now.timestamp())):
        raise Takeover("InvalidClock")
    left = receipt.values.get("left") if receipt and receipt.day == day else ceiling
    if type(left) is not int or not 0 <= left <= ceiling:
        raise Takeover("InvalidReservation")
    balances = allocation(state, task, max(0, limit - (ceiling - left)) * unit)
    return store.save(replace(state, foreground=balances)) if balances != state.foreground else state


class View:
    """Read semantic fields and controls from one immutable Maa capture."""

    def __init__(self, spec: Workflow, frame, kind: str):
        self.spec = spec
        self.frame = frame
        self.width = frame.width
        self.height = frame.image.shape[0] if hasattr(frame, "image") else 720
        self.kind = kind
        self._matches = {}
        self._boxes = {}

    def box(self, key):
        node = self.spec.signals[key]
        if node not in self._matches:
            self._matches[node] = self.frame.match([node])[1]
        return tuple(self._matches[node]) if self._matches[node] else None

    def has(self, key):
        return self.box(key) is not None

    def boxes(self, key):
        if key not in self._boxes:
            self._boxes[key] = [tuple(b) for b in self.frame.boxes(self.spec.signals[key])]
        return self._boxes[key].copy()

    def covers(self, key):
        return self.frame.covers(self.spec.surfaces[key])

    def _read(self, key, box, lines):
        field = self.spec.reads[key]
        if box is None and field.anchor:
            box = self.frame.match([field.anchor])[1]
            if not box:
                return [] if lines else None
        return self.frame.items(field, box) if lines else self.frame.text(field, box)

    def match(self, key, box=None):
        return self._read(key, box, False)

    def items(self, key, box=None):
        return self._read(key, box, True)


class Panel:
    """Use the declarative command and recheck its evidence on the frame Maa will click."""

    def __init__(self, device, domain, preflight):
        self.device = device
        self.spec = device.manifest.activities[domain]
        self.catalog = self.spec.catalog
        self.preflight = preflight

    def go(self, page):
        self.preflight()
        return NavService(self.device).go(page)

    def clean(self):
        spec = self.device.manifest
        return self.device.run(spec.entry_for("observe"), set(spec.pages.values()))

    def view(self, *expected):
        frame = self.device.runtime.observation()
        keys = expected or tuple(self.spec.scenes)
        node, _ = frame.match([self.spec.scenes[k] for k in keys])
        if not node:
            raise UnknownPage("UnknownPanel")
        return View(self.spec, frame, next(k for k in keys if self.spec.scenes[k] == node))

    def wait(self, name):
        step = self.spec.waits[name]
        self.preflight()
        proof = self.device.runtime.run(step.entry, {self.spec.scenes[k] for k in step.targets})
        self.preflight()
        return next(k for k in step.targets if self.spec.scenes[k] == proof.terminal)

    def act(self, command, check=None, *, restrict=None):
        step = self.spec.commands[command]
        self.preflight()

        def verify(frame):
            if check is not None and not check(View(self.spec, frame, step.source)):
                return False
            self.preflight()
            return True

        proof = self.device.runtime.checked(step, verify, restrict=restrict)
        return next(k for k in step.targets if self.spec.scenes[k] == proof.terminal)


class Visit:
    """Compare-and-swap receipts. An interrupted input never grants a second permit."""

    def __init__(
        self,
        device,
        domain: str,
        task: str,
        store: StateStore,
        policy: Policy,
        now: datetime,
        *,
        clock=None,
        authorize=None,
    ):
        self.task, self.store, self.policy = task, store, policy
        self.now, self.clock = now, clock
        self._authorize = authorize
        if now.utcoffset() is None:
            raise Takeover("MissingTimezone")
        self.day = now.date().isoformat()
        self.midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        self.ledger = store.read()
        self.ledger.require_reconciled()
        self._pending = None
        self._last = now
        self.check()
        self.panel = Panel(device, domain, self.check)

    def instant(self):
        current = self.clock() if self.clock else self.now
        if current.utcoffset() is None or not self._last <= current < self.midnight:
            raise Takeover("ReinspectClock")
        self._last = current
        return current

    def check(self):
        current = self.instant()
        s = self.ledger
        if s.revision != self.store.read().revision or s.pending != self._pending or s.bag_lock:
            raise LedgerError("StaleVisit")
        if s.day > self.day or any(
            r.observed_at > int(current.timestamp()) for group in s.receipts.values() for r in group.values()
        ):
            raise Takeover("InvalidClock")
        if any(c.start > current.timestamp() or c.start >= c.end for c in s.cycles.values()) or any(
            p.start > p.observed_at or p.observed_at > current.timestamp() for p in s.tower.values()
        ):
            raise Takeover("InvalidClock")
        if s.batch and not self._admitted(s, current):
            raise Takeover("BusyLane")

    def _admitted(self, ledger, now):
        return ledger.batch.minimized and confirmed_online(ledger, now)

    def receipt(self, key):
        return self.ledger.receipts.get(self.task, {}).get(key)

    def available(self, energy):
        """Ordinary energy still uncommitted after protecting the other lane and other owners."""
        self.check()
        if type(energy) is not int or energy < 0:
            raise Takeover("InvalidEnergy")
        reserved = self.policy.reserve + sum(
            value for owner, value in self.ledger.foreground.items() if owner != self.task
        )
        batch = self.ledger.batch
        if batch and batch.pool == "normal":
            if not (batch.size in (10, 30) and 0 < batch.cost and batch.progress <= batch.size):
                raise Takeover("MissingCommitment")
            reserved += (batch.size - max(batch.progress, self.ledger.paid_floor, 1)) * batch.cost
        return max(0, energy - reserved)

    def debit(self, before, after, cost):
        """Explain an ordinary debit once across *all* visits sharing the same repeat slot."""
        self.check()
        energy, capacity = before
        remaining, limit = after
        if (
            not self._pending
            or any(type(n) is not int for n in (*before, *after, cost))
            or not 0 < cost <= energy
            or remaining < 0
            or capacity != limit
            or capacity <= 0
        ):
            raise Takeover("UnverifiedEnergy")
        batch = self.ledger.batch
        # The caller has verified the attempt/lantern and battle result. Drops
        # and chest grants can hide a debit, but cannot cause an extra debit.
        excess = max(0, energy - cost - remaining)
        if not batch or batch.pool != "normal":
            if excess:
                raise Takeover("UnverifiedEnergy")
            return {}
        return {**self._background(excess, {}), "front_spent": self.ledger.front_spent + cost}

    def observe_energy(self, before, after, updates=None):
        """Check successive UI observations without billing a second foreground action."""
        self.check()
        changes = dict(updates or {})
        energy, capacity = before
        remaining, limit = after
        if (
            capacity != limit
            or capacity <= 0
            or min(energy, remaining) < 0
            or any(type(n) is not int for n in (*before, *after))
        ):
            raise Takeover("ChangedTowerBalance")
        batch = self.ledger.batch
        if not batch or batch.pool != "normal":
            if remaining < energy:
                raise Takeover("ChangedTowerBalance")
            verify_energy(energy, capacity, 0, remaining)
        elif remaining != energy:
            if remaining > energy:
                # During a short confirmation window only one in-flight drop and one
                # below-cap regeneration tick can explain a rise.
                maximum = self.panel.device.manifest.battle.catalog["max_energy_drop"]
                if (
                    type(maximum) is not int
                    or maximum < 0
                    or remaining > energy + maximum + int(energy < capacity)
                ):
                    raise Takeover("UnverifiedEnergy")
            changes.update(self._background(max(0, energy - remaining), changes))
        return changes

    def _background(self, excess, changes):
        batch = self.ledger.batch
        paid = max(1, batch.progress, self.ledger.paid_floor, changes.get("paid_floor", 0))
        if not batch.cost or batch.size not in (10, 30) or paid > batch.size:
            raise Takeover("MissingCommitment")
        # Claim only the minimum number of further payments needed to explain
        # the difference. A partial refund can mask part of the last payment.
        additional = (excess + batch.cost - 1) // batch.cost
        if paid + additional > batch.size:
            raise Takeover("UnverifiedEnergy")
        return {
            "paid_floor": paid + additional,
            "possible_credit": True,
        }

    def save(self, **changes):
        self.check()
        self.ledger = self.store.save(replace(self.ledger, **changes))

    def authorize_order(self):
        self.check()
        if self._authorize is not None and not self._authorize():
            raise Takeover("OrderAuthorizationChanged")

    def begin_order(self, operation):
        self.authorize_order()
        self.begin(operation)

    def begin(self, operation):
        if self._pending:
            raise LedgerError("NestedInput")
        token = f"{self.task}/{operation}/{secrets.token_hex(12)}"
        self.save(pending=token)
        self._pending = token

    def finish(self, *, may_credit_energy=False, **changes):
        if not self._pending:
            raise LedgerError("MissingIntent")
        if may_credit_energy and self.ledger.batch and self.ledger.batch.pool == "normal":
            changes["possible_credit"] = True
        self.save(pending=None, **changes)
        self._pending = None

    def record(self, key, status, due=None, **values):
        stamp = self.instant()
        if due is not None and (due.utcoffset() is None or due <= stamp):
            raise Takeover("InvalidCooldown")
        item = Receipt(self.day, int(stamp.timestamp()), status, int(due.timestamp()) if due else 0, values)
        group = {**self.ledger.receipts.get(self.task, {}), key: item}
        return {**self.ledger.receipts, self.task: group}

    def note(self, key, status, due=None, **values):
        self.save(receipts=self.record(key, status, due, **values))


class ExclusiveVisit(Visit):
    """Exclusive extensions claim the existing batch slot before their first irreversible input."""

    def _admitted(self, ledger, now):
        batch = ledger.batch
        return (
            batch.task == self.task
            and batch.mode in ("scout", "special")
            and batch.ticket != ledger.last_ticket
            and 0 < batch.started <= now.timestamp()
            and batch.observed_at <= now.timestamp()
        )

    def available(self, energy):
        if self.ledger.batch:
            raise Takeover("BusyLane")
        return super().available(energy)
