import json
import os

import msgspec
import pytest

from sw_core.contracts import LedgerError
from sw_core.state import Batch, Ledger, StateStore


def test_atomic_ledger(tmp_path, monkeypatch):
    store = StateStore(tmp_path, "a")
    other = StateStore(tmp_path, "b")
    empty = Ledger(0, None, None, 0)
    assert store.read() == other.read() == empty
    batch = Batch("T", "online", "running")
    first = store.save(Ledger(0, batch, "pending", 20))
    assert first.revision == 1 and StateStore(tmp_path, "a").read() == first
    assert other.read() == empty
    with pytest.raises(LedgerError, match="StaleRevision"):
        store.save(empty)
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        first.require_reconciled()
    with store._exclusive(), pytest.raises(LedgerError):
        StateStore(tmp_path, "a").save(first)
    real = os.replace

    def fail(src, dst):
        if dst == store.path:
            raise OSError("interrupted")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(LedgerError):
        store.save(msgspec.structs.replace(first, pending=None))
    assert store.read() == first
    assert not list(store.path.parent.glob("tmp*"))


def test_corruption_quarantine(tmp_path):
    store = StateStore(tmp_path, "a")
    first = store.save(Ledger(0, None, None, 22))
    last = store.save(msgspec.structs.replace(first, pending="tx"))
    backup = store.path.with_suffix(".json.bak")
    assert json.loads(backup.read_bytes())["data"]["revision"] == 1
    raw = store.path.read_bytes()
    other = StateStore(tmp_path, "b")
    other.save(Ledger(0, None, None, 0))
    for bad in [
        raw[:40],
        raw.replace(b'"version":3', b'"version":4'),
        raw.replace(b'"tx"', b"null"),
        raw.replace(b":22", b":0"),
        other.path.read_bytes(),
        raw + b" ",
        b"",
    ]:
        assert bad != raw
        store.path.write_bytes(bad)
        with pytest.raises(LedgerError):
            store.read()
        with pytest.raises(LedgerError):
            store.save(last)
        assert store.path.read_bytes() == bad
    store.path.unlink()
    with pytest.raises(LedgerError, match="MissingLedger"):
        store.read()
    assert backup.exists()


def test_migrate_v1_only_after_verifying_integrity(tmp_path):
    store = StateStore(tmp_path, "legacy")
    store.path.parent.mkdir()
    original = Ledger(2, Batch("early", "online", "running"), "uncertain", 77)
    raw = store._pack(original, version=1)
    store.path.write_bytes(raw)
    assert store.read() == original and store.path.read_bytes() == raw
    saved = store.save(original)
    assert json.loads(store.path.read_bytes())["version"] == 3
    assert saved.crystal_refill_spent == 77 and saved.batch == original.batch
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        saved.require_reconciled()


def test_v2_preserves_ticket_locks_balances_and_rejects_downgraded_v3(tmp_path):
    from sw_core.state import Receipt, Totals

    store = StateStore(tmp_path, "upgraded")
    store.path.parent.mkdir()
    batch = Batch(
        "old", "online", "running", task="Owner", cost=8, size=30, started=100, observed_at=110, progress=2
    )
    old = Ledger(
        42, batch, "pending", 300, friend_spent=120, bag_lock="bag", totals={"Owner": Totals(1, 8, 80)}
    )
    raw = store._pack(old, version=2)
    store.path.write_bytes(raw)
    assert store.read() == old and store.path.read_bytes() == raw
    new = store.save(
        msgspec.structs.replace(old, receipts={"One": {"row": Receipt("2026-10-02", 120, "seen")}})
    )
    assert store.read() == new and new.batch == batch and new.friend_spent == 120
    assert json.loads(store.path.read_bytes())["version"] == 3
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        new.require_reconciled()
    for downgraded in (
        new,
        msgspec.structs.replace(old, batch=msgspec.structs.replace(batch, mode="single")),
    ):
        store.path.write_bytes(store._pack(downgraded, version=2))
        with pytest.raises(LedgerError, match="InvalidLegacy"):
            store.read()
