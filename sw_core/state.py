"""One local ledger per profile. Bad or stale data must never grant a fresh budget."""

import hashlib
import msvcrt
import os
import tempfile
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal

import msgspec

from sw_core.contracts import LedgerError

Count = Annotated[int, msgspec.Meta(ge=0)]
Token = Annotated[str, msgspec.Meta(min_length=1, max_length=128)]


class Batch(msgspec.Struct, frozen=True, forbid_unknown_fields=True, omit_defaults=True):
    ticket: Token
    mode: Literal["online", "scout", "single", "special"]
    status: Literal["starting", "running", "settling"]
    task: str = ""
    target: str = ""
    floor: str = ""
    pool: Literal["normal", "dimension"] = "normal"
    loot: str = ""
    size: Count = 0
    cost: Count = 0
    started: Count = 0
    due: Count = 0
    progress: Count = 0
    pre_luck: Count | None = None
    wins: Count | None = None
    sale_done: bool = False
    pre_energy: Count | None = None
    pre_capacity: Count | None = None
    observed_at: Count = 0
    min_wins: Count = 0
    max_wins: Count = 0
    mission_row: str = ""
    prior: Count = 0
    snapshot_at: Count = 0
    minimized: bool = False
    duration: Count = 0
    fragments: Count | None = None


class Totals(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    batches: Count = 0
    wins: Count = 0
    energy: Count = 0


class Receipt(msgspec.Struct, frozen=True, forbid_unknown_fields=True, omit_defaults=True):
    """Per-item evidence, including cooldowns which can span several reset boundaries."""

    day: Token
    observed_at: Count
    status: Token
    due: Count = 0
    values: dict[Token, Count] = msgspec.field(default_factory=dict)


class Cycle(msgspec.Struct, frozen=True, forbid_unknown_fields=True, omit_defaults=True):
    """One refresh, week or month. Item limits and budgets survive process restarts."""

    start: Count
    end: Count
    counts: dict[Token, Count] = msgspec.field(default_factory=dict)
    spent: dict[Token, Count] = msgspec.field(default_factory=dict)
    opening_mana: Count | None = None


class TowerProgress(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Last verified cleared floor in one monthly window, keyed by difficulty."""

    start: Count
    floor: Count
    observed_at: Count


class MissionRow(msgspec.Struct, frozen=True, forbid_unknown_fields=True, omit_defaults=True):
    current: Count
    target: Annotated[int, msgspec.Meta(gt=0)]
    claimed: bool
    dungeon: str = ""


class DailySnapshot(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    day: Token
    observed_at: Count
    expires_at: Count
    rows: dict[Token, MissionRow]
    points: Count
    rewards: dict[Token, bool]

    def valid(self, now, catalog=None) -> bool:
        if now.utcoffset() is None:
            return False
        return (
            self.day == now.date().isoformat()
            and now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            <= self.observed_at
            <= now.timestamp()
            < self.expires_at
            and self.expires_at
            == int((now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            and len(self.rows) == 10
            and len(self.rewards) == 5
            and 0 <= self.points <= 100
            and all(
                key.isdecimal() and (not value or int(key) <= self.points)
                for key, value in self.rewards.items()
            )
            and (
                catalog is None
                or (
                    {k: row.target for k, row in self.rows.items()} == catalog["targets"]
                    and self.rewards.keys() == {str(t) for t in catalog["tiers"]}
                    and self.rows["luck_one"].current
                    == min(self.rows["luck_one"].target, self.rows["luck_two"].current)
                )
            )
            and all(
                0 <= row.current <= row.target and (not row.claimed or row.current == row.target)
                for row in self.rows.values()
            )
        )


class Ledger(msgspec.Struct, frozen=True, forbid_unknown_fields=True, omit_defaults=True):
    revision: Count
    batch: Batch | None
    pending: Token | None
    crystal_refill_spent: Count
    friend_spent: Count = 0
    bag_lock: Token | None = None
    day: str = ""
    totals: dict[str, Totals] = msgspec.field(default_factory=dict)
    foreground: dict[str, Count] = msgspec.field(default_factory=dict)
    last_ticket: Token | None = None
    last_luck: Count | None = None
    receipts: dict[Token, dict[Token, Receipt]] = msgspec.field(default_factory=dict)
    daily: DailySnapshot | None = None
    # While a rescan is in progress the last verified counts can only veto
    # regressions. They no longer authorize new farming.
    daily_floor: DailySnapshot | None = None
    # Lower bound for entries already debited on the active ordinary batch.
    # Foreground visits can observe a debit before the next repeat-panel poll.
    paid_floor: Count = 0
    front_spent: Count = 0
    possible_credit: bool = False
    shop_refresh: dict[Token, Count] = msgspec.field(default_factory=dict)
    cycles: dict[Token, Cycle] = msgspec.field(default_factory=dict)
    tower: dict[Token, TowerProgress] = msgspec.field(default_factory=dict)

    @property
    def protect_online(self):
        return self.batch is not None and self.batch.mode == "online"

    def require_reconciled(self):
        if self.pending is not None or self.bag_lock is not None:
            raise LedgerError("PendingConfirmation")
        if self.daily is not None and self.daily_floor is not None:
            raise LedgerError("AmbiguousDailyEvidence")
        for key, cycle in self.cycles.items():
            if (
                cycle.start >= cycle.end
                or cycle.end > self.shop_refresh.get(key, cycle.end)
                or bool(cycle.spent.get("mana")) != bool(cycle.opening_mana)
                or cycle.spent.get("mana", 0) > (cycle.opening_mana or 0)
                or not cycle.counts
                or not cycle.spent
                or not all(cycle.counts.values())
                or not all(cycle.spent.values())
            ):
                raise LedgerError("InvalidCycleReceipt")
        if (self.paid_floor or self.front_spent or self.possible_credit) and (
            not self.batch
            or self.batch.mode != "online"
            or self.batch.pool != "normal"
            or self.paid_floor > self.batch.size
        ):
            raise LedgerError("UnboundDebit")


class Envelope(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    version: Literal[1, 2, 3, 4]
    profile: str
    data: Ledger
    sha256: str


class StateStore:
    def __init__(self, root: Path, profile: str, *, owner: bytes = b"", require_existing=False):
        if not profile:
            raise LedgerError("MissingProfile")
        directory = hashlib.sha256(profile.encode()).hexdigest()
        self.profile = hashlib.sha256(directory.encode() + owner).hexdigest()
        self.path = root / directory / "state.json"
        self.require_existing = require_existing

    @contextmanager
    def _exclusive(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.with_suffix(".lock").open("a+b") as lock:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        except (OSError, msgspec.DecodeError, ValueError, TypeError, OverflowError) as exc:
            raise LedgerError("LedgerUnavailable") from exc

    def _pack(self, data: Ledger, version=4) -> bytes:
        digest = hashlib.sha256(msgspec.json.encode([version, self.profile, data])).hexdigest()
        return msgspec.json.encode(Envelope(version, self.profile, data, digest))

    def _read(self) -> Ledger:
        if not self.path.exists():
            if self.require_existing or any(self.path.parent.glob("state.json*")):
                raise LedgerError("MissingLedger")
            return Ledger(0, None, None, 0)
        raw = self.path.read_bytes()
        record = msgspec.json.decode(raw, type=Envelope)
        # Canonical encoding rejects duplicate keys, cross-profile copies and corrupted counters.
        if record.data.revision < 1 or self._pack(record.data, record.version) != raw:
            raise LedgerError("InvalidLedger")
        if record.version == 1:
            legacy = msgspec.json.decode(raw)["data"]
            if len(legacy) != 4 or (record.data.batch and len(legacy["batch"]) != 3):
                raise LedgerError("InvalidLegacyLedger")
        batch = record.data.batch
        if record.version < 4 and (
            record.data.shop_refresh
            or record.data.cycles
            or record.data.tower
            or (batch and (batch.mode == "special" or batch.duration or batch.fragments is not None))
        ):
            raise LedgerError("InvalidLegacyLedger")
        if record.version < 3 and (
            record.data.receipts
            or record.data.paid_floor
            or record.data.front_spent
            or record.data.possible_credit
            or record.data.daily is not None
            or record.data.daily_floor is not None
            or (
                record.data.batch
                and (
                    record.data.batch.mode == "single"
                    or record.data.batch.mission_row
                    or record.data.batch.prior
                    or record.data.batch.snapshot_at
                    or record.data.batch.minimized
                )
            )
        ):
            raise LedgerError("InvalidLegacyLedger")
        return record.data

    def read(self) -> Ledger:
        with self._exclusive():
            return self._read()

    def _atomic(self, path: Path, raw: bytes):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def save(self, update: Ledger) -> Ledger:
        """Compare-and-swap by revision. Backup is evidence, never automatically restored."""
        with self._exclusive():
            before = self._read()
            if before.revision != update.revision:
                raise LedgerError("StaleRevision")
            after = msgspec.structs.replace(update, revision=before.revision + 1)
            raw = self._pack(after)
            msgspec.json.decode(raw, type=Envelope)
            backup = self.path.with_suffix(".json.bak")
            self._atomic(backup, self._pack(before) if before.revision else raw)
            self._atomic(self.path, raw)
            return after
