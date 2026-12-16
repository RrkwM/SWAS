"""Offline gates and accounting. No private media, OCR model or game connection required."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import msgspec
import pytest

from sw_core import scout, scout_ui, special
from sw_core.contracts import LedgerError, Policy, Screen, Takeover
from sw_core.foreground import ExclusiveVisit
from sw_core.resources import BUNDLE, Manifest, read_manifest
from sw_core.scout_ticket import Inspection, assess
from sw_core.state import Batch, Ledger, Receipt, StateStore, Totals

NOW = datetime(2026, 12, 16, 11, tzinfo=timezone.utc)
STAMP = int(NOW.timestamp())
POLICY = Policy(20, False, False, 0, False, False, False, reserve=10)
SCOUT = scout.Options("Giant", 4, False, True, 180)
SPECIAL = special.Options("Secret", False, 180, 3, 12)


def make_visit(root, domain="scout", *, batch=None, **state):
    spec = msgspec.convert(read_manifest(BUNDLE), type=Manifest)
    calls = []
    device = SimpleNamespace(
        manifest=spec, runtime=SimpleNamespace(observation=lambda: calls.append("capture"))
    )
    store = StateStore(root, domain)
    store.save(Ledger(0, batch, state.pop("pending", None), 0, **state))
    task = "ScoutBattle" if domain == "scout" else "FarmSpecialMonster"
    return ExclusiveVisit(device, domain, task, store, POLICY, NOW), calls


@pytest.mark.parametrize("domain", ("scout", "special"))
def test_unset_and_no_launch_route(tmp_path, domain):
    ctx, calls = make_visit(tmp_path, domain)
    mod = scout if domain == "scout" else special
    assert mod.Options().quote_only and mod.Options().energy_budget == 0
    assert mod.visit(ctx, mod.Options()) > NOW and not calls
    assert not ctx.ledger.batch and not ctx.ledger.receipts
    assert not {"launch", "start", "settle", "pay"}.intersection(ctx.panel.spec.commands)
    assert all(v["calibrated"] is False for v in ctx.panel.catalog["calibration"].values())


@pytest.mark.parametrize(
    "options",
    (
        replace(SCOUT, target="Unknown"),
        replace(SCOUT, override_luck=1),
        replace(SCOUT, quote_only=0),
        replace(SCOUT, hours=2.0),
        replace(SCOUT, hours=6),
        replace(SCOUT, energy_budget=-1),
        replace(SPECIAL, battles=True),
        replace(SPECIAL, fragments=-1),
        replace(SPECIAL, quote_only=None),
    ),
)
def test_reject_ambiguous_options(tmp_path, options):
    mod = scout if isinstance(options, scout.Options) else special
    ctx, calls = make_visit(tmp_path, "scout" if mod == scout else "special")
    with pytest.raises(Takeover):
        mod.visit(ctx, options)
    assert not calls and not ctx.ledger.receipts


@pytest.mark.parametrize(
    ("luck", "override", "enter"), ((0, False, True), (44, False, False), (44, True, True))
)
def test_fresh_luck_and_explicit_override(tmp_path, monkeypatch, luck, override, enter):
    ctx, calls = make_visit(tmp_path, day=NOW.date().isoformat(), last_luck=44 - luck)
    panel = Screen("panel", dict(luck=luck, energy=800, capacity=200, pool="normal"))
    monkeypatch.setattr(scout_ui, "open_repeat", lambda ctx: panel)
    monkeypatch.setattr(scout_ui, "close_repeat", lambda ctx, v: calls.append(v))

    def price(ctx, options, frame):
        assert options.quote_only and frame.luck == luck and frame.target == options.target
        calls.append("quote")
        return ctx.midnight

    monkeypatch.setattr(scout, "_price", price)
    due = scout.visit(ctx, scout.Options("Giant", 4, override_luck=override))
    assert NOW < due <= ctx.midnight and calls[0] == panel
    assert ("quote" in calls) == enter
    assert ctx.ledger.last_luck == 44 - luck and not ctx.ledger.batch
    if not enter:
        receipt = ctx.receipt("Giant")
        assert receipt.status == "waiting_luck" and receipt.values == {"luck": luck}


def test_missing_luck_never_assumed_zero(tmp_path, monkeypatch):
    ctx, calls = make_visit(tmp_path, last_luck=0)
    monkeypatch.setattr(scout_ui, "open_repeat", lambda ctx: Screen("panel", {}))
    monkeypatch.setattr(scout_ui, "close_repeat", lambda ctx, v: calls.append("closed"))
    with pytest.raises(Takeover, match="InvalidNumber"):
        scout.visit(ctx, SCOUT)
    assert calls == ["closed"] and not ctx.ledger.receipts


@pytest.mark.parametrize("domain", ("scout", "special"))
@pytest.mark.parametrize("status", ("starting", "running", "settling"))
def test_own_ticket_reinspected_without_replaying_or_dismissing(tmp_path, domain, status):
    task = "ScoutBattle" if domain == "scout" else "FarmSpecialMonster"
    batch = Batch("existing", domain, status, task=task, started=STAMP - 30, observed_at=STAMP - 20)
    ctx, calls = make_visit(tmp_path, domain, batch=batch)
    before = ctx.store.read()
    with pytest.raises(Takeover, match="UnconfirmedExclusiveTicket"):
        if domain == "scout":
            scout.visit(ctx, SCOUT)
        else:
            special.visit(ctx, SPECIAL)
    assert calls == ["capture"] and ctx.store.read() == before


@pytest.mark.parametrize("mode", ("online", "special", "single", "scout"))
def test_luck_override_never_relaxes_exclusivity(tmp_path, mode):
    batch = Batch("busy", mode, "running", task="Other", started=STAMP - 30)
    with pytest.raises(Takeover, match="BusyLane"):
        make_visit(tmp_path, batch=batch)


@pytest.mark.parametrize("state", ({"bag_lock": "bag"}, {"pending": "payment"}))
def test_unresolved_transaction_blocks_inspection(tmp_path, state):
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        make_visit(tmp_path, **state)


def test_reserve_budget_and_immutable_quote(tmp_path):
    ctx, _ = make_visit(
        tmp_path,
        day=NOW.date().isoformat(),
        foreground={"WorldBoss": 30, "GuildMaze": 10},
        totals={"ScoutBattle": Totals(1, 0, 55)},
        last_luck=44,
    )
    before = ctx.store.read()
    assert assess(ctx, SCOUT, 175, 125) == ("uncalibrated", True)
    assert assess(ctx, SCOUT, 174, 125) == ("budget", False)
    assert assess(ctx, SCOUT, 1000, 126) == ("budget", False)
    assert assess(ctx, replace(SCOUT, quote_only=True), 100, 125) == ("quoted", False)
    assert assess(ctx, replace(SCOUT, energy_budget=0), 1000, 1) == ("budget", False)
    assert ctx.store.read() == before
    with pytest.raises(Takeover):
        assess(ctx, SCOUT, 1000, True)
    for marker in ctx.panel.catalog["calibration"].values():
        marker["calibrated"] = True
    with pytest.raises(Takeover, match="MissingExclusiveReceiptRoute"):
        assess(ctx, SCOUT, 1000, 1)
    assert ctx.store.read() == before


def test_boundary_reinspect_and_stale_ledger(tmp_path):
    ctx, _ = make_visit(tmp_path, day="2026-12-15", totals={"ScoutBattle": Totals(3, 0, 1000)})
    assert assess(ctx, SCOUT, 200, 150) == ("uncalibrated", True)
    ctx.clock = lambda: ctx.midnight
    with pytest.raises(Takeover, match="ReinspectClock"):
        assess(ctx, SCOUT, 200, 150)
    ctx.clock = None
    ctx.store.save(msgspec.structs.replace(ctx.ledger, pending="new"))
    with pytest.raises(LedgerError, match="StaleVisit"):
        assess(ctx, SCOUT, 200, 150)


@pytest.mark.parametrize(
    ("attempts", "fragments", "reached"), ((3, 0, True), (0, 12, True), (2, 11, False), (4, 20, True))
)
def test_special_reaches_either_cutoff(tmp_path, attempts, fragments, reached):
    assert special.reached(SPECIAL, attempts, fragments) == reached
    item = Receipt(
        NOW.date().isoformat(),
        STAMP - 60,
        "verified",
        STAMP + 3600,
        dict(attempts=attempts, fragments=fragments),
    )
    ctx, calls = make_visit(tmp_path, "special", receipts={"FarmSpecialMonster": {"progress_Secret": item}})
    if reached:
        assert special.visit(ctx, SPECIAL) > NOW and ctx.receipt("Secret").status == "goal"
    else:
        assert special._limit(ctx, SPECIAL) is None
    assert not calls and ctx.receipt("progress_Secret") == item
    assert special._limit(ctx, replace(SPECIAL, target="Hero")) is None


def test_expired_event_needs_fresh_observation(tmp_path):
    item = Receipt("2026-12-15", STAMP - 3600, "verified", STAMP, dict(attempts=8, fragments=16))
    ctx, calls = make_visit(tmp_path, "special", receipts={"FarmSpecialMonster": {"progress_Secret": item}})
    assert special._limit(ctx, SPECIAL) is None
    assert special._limit(ctx, replace(SPECIAL, battles=0, fragments=0)) == "no_limit"
    due = special.visit(ctx, replace(SPECIAL, energy_budget=0))
    assert due == ctx.midnight and ctx.receipt("Secret").status == "budget" and not calls
    assert ctx.midnight < NOW + timedelta(days=1)


def repeat(energy=800, capacity=900, luck=44, **extra):
    return Screen("panel", dict(pool="normal", energy=energy, capacity=capacity, luck=luck) | extra)


@pytest.mark.parametrize(
    "mutate",
    (
        {"target": "Steel"},
        {"hours": 2},
        {"quote_only": True},
        {"override_luck": False},
        {"energy_budget": 0},
    ),
)
def test_stale_inspection_grants_nothing(tmp_path, mutate):
    ctx, _ = make_visit(tmp_path)
    ticket = Inspection.open(ctx, SCOUT, repeat())
    with pytest.raises(Takeover, match="StaleInspection"):
        ticket.check(ctx, replace(SCOUT, **mutate))
    assert not ctx.ledger.batch and not ctx.ledger.receipts


@pytest.mark.parametrize(
    ("before", "after"),
    (
        (repeat(), repeat(799)),
        (repeat(801), repeat(800)),
        (repeat(801), repeat(802)),
        (repeat(), repeat(capacity=901)),
        (repeat(), repeat(pool="dimension")),
        (repeat(), Screen("result", {})),
    ),
)
def test_no_debit_or_double_recovery_on_exit(tmp_path, before, after):
    ctx, _ = make_visit(tmp_path)
    ticket = Inspection.open(ctx, SCOUT, repeat())
    with pytest.raises(Takeover):
        ticket.receipt(ctx, SCOUT, before, after, "not_visible", ctx.midnight)
    assert not ctx.ledger.receipts


def test_quote_does_not_grant_start_or_replay(tmp_path):
    ctx, _ = make_visit(tmp_path, last_luck=44)
    ticket = Inspection.open(ctx, SCOUT, repeat())
    offer = scout.Offer(4, 135, 50, (1, 1, 1, 1), True)
    bad = (replace(offer, selected=False), replace(offer, hours=8), replace(offer, runs=0))
    for wrong in bad:
        with pytest.raises(Takeover, match="UnconfirmedScoutQuote"):
            ticket.receipt(ctx, SCOUT, repeat(), repeat(), "selected", ctx.midnight, offer=wrong)
    ticket.receipt(ctx, SCOUT, repeat(), repeat(801), "selected", ctx.midnight, offer=offer)
    assert ctx.receipt("Giant").status == "uncalibrated"
    assert ctx.ledger.last_luck == 44
    assert ctx.ledger.batch is None and ctx.ledger.pending is None and not ctx.ledger.totals
    with pytest.raises(Takeover, match="StaleInspection"):
        ticket.receipt(ctx, SCOUT, repeat(), repeat(), "selected", ctx.midnight, offer=offer)


def test_other_profile_is_not_an_inspection_owner(tmp_path):
    ctx, _ = make_visit(tmp_path)
    ticket = Inspection.open(ctx, SCOUT, repeat())
    store = StateStore(tmp_path, "alternate")
    assert store.save(Ledger(0, None, None, 0)) == ctx.ledger
    ctx.store = store
    with pytest.raises(Takeover, match="StaleInspection"):
        ticket.check(ctx, SCOUT)


def test_active_repeat_state_and_uncalibrated_markers(tmp_path):
    ctx, _ = make_visit(tmp_path)
    with pytest.raises(Takeover, match="UnownedBattle"):
        Inspection.open(ctx, SCOUT, Screen("running", {"energy": 0}))
    with pytest.raises(Takeover, match="StaleInspection"):
        options = replace(SCOUT, override_luck=False)
        Inspection.open(ctx, options, repeat()).check(ctx, options)
    ctx.task = "FarmSpecialMonster"
    with pytest.raises(Takeover, match="InvalidExclusiveOwner"):
        scout.visit(ctx, SCOUT)


@pytest.mark.parametrize("domain", ("scout", "special"))
def test_uncalibrated_ocr_never_authorizes_a_click(tmp_path, domain):
    ctx, calls = make_visit(tmp_path, domain)
    spec = ctx.panel.spec
    for key in spec.catalog["required_ocr"]:
        node = spec.signals[key]
        original = spec.ocr[node]
        spec.ocr[node] = msgspec.structs.replace(original, calibrated=False)
        with pytest.raises(Takeover, match="UncalibratedExclusiveControl"):
            if domain == "scout":
                scout.visit(ctx, SCOUT)
            else:
                special.visit(ctx, SPECIAL)
        spec.ocr[node] = original
    assert not calls and not ctx.ledger.receipts


def test_special_one_limit_and_changed_cutoffs(tmp_path):
    ctx, _ = make_visit(tmp_path, "special")
    ticket = Inspection.open(ctx, SPECIAL, repeat())
    only_runs = replace(SPECIAL, fragments=0)
    only_items = replace(SPECIAL, battles=0)
    assert special.reached(only_runs, 3, None)
    assert special.reached(only_items, None, 12)
    with pytest.raises(Takeover, match="StaleInspection"):
        ticket.check(ctx, only_items)
    with pytest.raises(Takeover, match="InvalidExclusiveCount"):
        special.reached(only_items, 0, None)
    assert not ctx.ledger.batch and not ctx.ledger.receipts


@pytest.mark.parametrize(
    "second,outcome,taps",
    [
        ("same", "pass", 2),
        ("panel", "pass", 1),
        ("changed", "refuse", 1),
        ("missing", "unknown", 1),
        ("repeat", "unknown", 2),
        ("revoked", "refuse", 1),
        ("stale", "refuse", 1),
    ],
)
def test_missed_close_can_only_retry_same_read_only_offer(monkeypatch, second, outcome, taps):
    from sw_core.contracts import UnknownPage

    ctx = SimpleNamespace()
    ticket = SimpleNamespace(check=lambda *_: second != "revoked" or not sent)
    sent = []

    def current(*keys):
        if second == "missing":
            raise UnknownPage("UnknownPanel")
        return SimpleNamespace(kind="panel" if second == "panel" else "list", quote=second != "changed")

    def act(key, authorize):
        assert key == "back"
        presented = SimpleNamespace(quote=not sent or second != "stale")
        if not authorize(presented):
            raise Takeover("Unconfirmed")
        sent.append(key)
        if len(sent) == 1 or second == "repeat":
            raise UnknownPage("NoVerifiedTerminal")
        return "panel"

    ctx.panel = SimpleNamespace(act=act, view=current)
    monkeypatch.setattr(scout_ui, "centered", lambda v, k: k == "detail_x")
    monkeypatch.setattr(scout, "quote", lambda v, target: v.quote)
    if outcome == "pass":
        scout._close_quote(ctx, SCOUT, ticket, True)
    else:
        with pytest.raises(UnknownPage if outcome == "unknown" else Takeover):
            scout._close_quote(ctx, SCOUT, ticket, True)
    assert sent == ["back"] * taps
