"""One local ledger per profile. Bad or stale data must never grant a fresh budget."""

import hashlib
import msvcrt
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

import msgspec

from sw_core.contracts import LedgerError

Count = Annotated[int, msgspec.Meta(ge=0)]
Token = Annotated[str, msgspec.Meta(min_length=1, max_length=128)]


class Batch(msgspec.Struct, frozen=True, forbid_unknown_fields=True, omit_defaults=True):
    ticket: Token
    mode: Literal["online", "scout"]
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


class Totals(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    batches: Count = 0
    wins: Count = 0
    energy: Count = 0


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

    @property
    def protect_online(self):
        return self.batch is not None and self.batch.mode == "online"

    def require_reconciled(self):
        if self.pending is not None or self.bag_lock is not None:
            raise LedgerError("PendingConfirmation")


class Envelope(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    version: Literal[1, 2]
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

    def _pack(self, data: Ledger, version=2) -> bytes:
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
