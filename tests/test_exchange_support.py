"""Domain-only store tests. No controller, generator, private images or model required."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import msgspec
import pytest

from sw_core import craft
from sw_core.contracts import LedgerError, Policy, Takeover
from sw_core.exchange_plan import Options
from sw_core.foreground import Visit
from sw_core.resources import BUNDLE, Manifest, read_manifest
from sw_core.state import StateStore

NOW = datetime(2026, 12, 13, 10, tzinfo=timezone.utc)
POLICY = Policy(20, False, False, 0, False, False, False)
MANIFEST = msgspec.convert(read_manifest(BUNDLE), type=Manifest)


def context(tmp_path, task="ExchangeShopWeekly", now=NOW):
    domain = "craft" if task == "WeeklyCraft" else "exchange"
    device = SimpleNamespace(manifest=MANIFEST)
    ctx = Visit(device, domain, task, StateStore(tmp_path, "owner"), POLICY, now)
    ctx.panel = SimPanel(ctx, domain)
    return ctx


def simulated_checkout(tmp_path, task="ExchangeShopWeekly", now=NOW):
    """Exercise settlement with a simulated receipt path, leaving the shipped catalog untouched."""
    ctx = context(tmp_path, task, now)
    panel = ctx.panel
    extras = {**panel.catalog["extras"], "receipt_dialog": {"calibrated": True}}
    panel.catalog = {**panel.catalog, "extras": extras}
    panel.spec = msgspec.structs.replace(panel.spec, catalog=panel.catalog)
    return ctx


class Screen:
    width = 1280

    def __init__(self, domain, kind):
        self.kind = kind
        self.spec = MANIFEST.activities[domain]
        self.labels = {}
        self.controls = {}
        self.background = set()
        self.rows = []
        self.frame = SimpleNamespace(covers=lambda _area: "grass" in self.background)

    def match(self, key, box=None):
        return self.labels.get((key, box), self.labels.get(key))

    def items(self, key, box=None):
        return self.rows

    def boxes(self, key):
        return self.controls.get(key, [])

    def box(self, key):
        return self.boxes(key)[0] if self.boxes(key) else None

    def has(self, key):
        return bool(self.box(key))

    def covers(self, key):
        return key in self.background


class SimPanel:
    def __init__(self, ctx, domain):
        self.ctx = ctx
        self.spec = MANIFEST.activities[domain]
        self.catalog = self.spec.catalog
        self.views = {}
        self.inputs = []
        self.observed = []
        self.transitions = {}
        self.fresh = {}

    def go(self, page):
        assert page == "home"
        self.observed.append(page)

    def view(self, *names):
        for key in names:
            if key in self.views:
                return self.views[key]
        pytest.fail("unexpected scene " + str(names))

    def act(self, command, check=None, *, restrict=None):
        spend = command.startswith("buy") or command == "make"
        assert bool(self.ctx.store.read().pending) == spend
        before, after = self.transitions[command]
        if check:
            if not check(self.fresh.get(command, before)):
                raise Takeover("ChangedInput")
        self.inputs.append(command)
        self.views[after.kind] = after
        return after.kind

    def wait(self, name):
        self.observed.append(name)


def recipe(*, item="Reappraisal", spent=0, left=3, price=50, balance=1000, rounded=False, stock=4):
    view = Screen("craft", "detail")
    cat = view.spec.catalog
    spec = cat["items"][item]
    view.controls.update(
        wallet=[(1021, 98, 36, 39)],
        mana=[(750, 639, 31, 33)],
        produce=[(776, 598, 73, 42)],
        selected=[(305, 85, 88, 35)],
    )
    view.controls[spec["output"]] = [(500, 285, 77, 79)]
    view.labels.update(
        title=("", cat["titles"][spec["key"]], str(left - spent)),
        limit=("", "3"),
        pack=("", "1"),
        amount=("", "1"),
        stock=("", str(stock + spent)),
        balance=("", str(balance if rounded else balance - price * spent), "M" if rounded else ""),
        cost=(str(price),),
    )
    keys = spec["materials"]
    origin = 624 if len(keys) == 4 else 731
    for index, key in enumerate(keys):
        x = origin + 107 * index
        icon = (x, 462, 55, 55)
        view.controls[key] = [icon]
        need = index + 1
        count = f"{90 + index - spent * need}/{need}"
        amount = view.spec.reads["material"].parse(count)
        view.labels["material", icon] = amount
        view.rows.append((amount, (x - 10, 530, 75, 22)))
    return view


def workshop(ctx, before, after=None):
    p = ctx.panel
    island = Screen("craft", "island")
    building = Screen("craft", "building")
    for page in (island, building):
        page.controls["lab"] = [(781, 346, 94, 69)]
        page.background.add("grass")
    building.controls["magic"] = [(934, 670, 68, 34)]
    desk = Screen("craft", "desk")
    desk.controls.update(selected=[(305, 85, 88, 35)], exit=[(1195, 36, 40, 40)])
    p.transitions = {
        "select": (island, building),
        "open": (building, desk),
        "close": (desk, building),
        "unselect": (building, island),
        "make": (before, after),
    }
    p.views.update(island=island, detail=before)
    return p


CRAFT = Options(("Reappraisal",), {"Reappraisal": 1}, True, {"mana": 1000})


@pytest.mark.parametrize("item", ["Reappraisal", "AncientReappraisal"])
def test_craft_requires_unique_materials_and_confirmed_locations(item):
    view = recipe(item=item)
    assert craft._recipe(view, item).sufficient
    for key in ("title", "pack", "amount", "balance", "cost", "stock", "limit"):
        bad = recipe(item=item)
        bad.labels.pop(key)
        assert craft._recipe(bad, item) is None
    for key in ("produce", "mana", "wallet", view.spec.catalog["items"][item]["output"]):
        bad = recipe(item=item)
        x, y, w, h = bad.controls[key][0]
        bad.controls[key] = [(x + 50, y, w, h)]
        assert not craft._recipe(bad, item)
    for key in ("pack", "amount"):
        bad = recipe(item=item)
        bad.labels[key] = ("", "2")
        assert not craft._recipe(bad, item)
    bad = recipe(item=item)
    bad.rows.pop()
    assert not craft._recipe(bad, item)
    bad = recipe(item=item)
    bad.rows[0] = (bad.rows[1][0], bad.rows[0][1])
    assert not craft._recipe(bad, item)
    bad = recipe(item=item)
    bad.controls["shard" if item == "Reappraisal" else "water"] = [(1000, 462, 55, 55)]
    assert not craft._recipe(bad, item)
    assert not craft._recipe(recipe(item=item, left=4), item)
    assert not craft._recipe(view, "Creature")


def test_safe_island_entry_and_clear_selection(tmp_path):
    ctx = context(tmp_path, "WeeklyCraft")
    p = workshop(ctx, recipe())
    island = p.views["island"]
    island.background.clear()
    due = craft.visit(ctx, CRAFT)
    assert not p.inputs and ctx.receipt("workshop").status == "unseen"
    assert due == NOW + timedelta(minutes=p.catalog["recheck_minutes"])
    assert ctx.receipt("workshop").due == int(due.timestamp())
    island.background.add("grass")
    island.controls["lab"] *= 2
    craft.visit(ctx, CRAFT)
    assert not p.inputs
    island.controls["lab"].pop()
    craft.visit(ctx, replace(CRAFT, budgets={"mana": 0}))
    assert p.inputs == ["select", "open", "close", "unselect"]
    assert ctx.receipt("Reappraisal").status == "quoted"
    assert not ctx.ledger.cycles and not ctx.ledger.pending


@pytest.mark.parametrize("case", ["quota", "materials", "threshold", "rounding"])
def test_craft_insufficient_never_substitutes(tmp_path, case):
    ctx = simulated_checkout(tmp_path, "WeeklyCraft")
    if case == "threshold":
        before = recipe(balance=250)
    elif case == "rounding":
        before = recipe(price=200_000, balance=2, rounded=True)
    elif case == "quota":
        before = recipe(left=0)
    else:
        before = recipe()
        amount = before.spec.reads["material"].parse("0/1")
        before.labels["material", before.box("fire")] = amount
        before.rows[0] = (amount, before.rows[0][1])
    panel = workshop(ctx, before)
    keys = ("Reappraisal", "AncientReappraisal") if case != "quota" else CRAFT.order
    craft.visit(ctx, Options(keys, dict.fromkeys(keys, 1), True, {"mana": 0}))
    assert ctx.receipt("Reappraisal").status == ("exhausted" if case == "quota" else "insufficient")
    assert not ctx.receipt("AncientReappraisal") and "make" not in panel.inputs
    assert not ctx.ledger.cycles and not ctx.ledger.pending


@pytest.mark.parametrize("item", ["Reappraisal", "AncientReappraisal"])
def test_craft_confirmed_once_and_aggregate_threshold(tmp_path, item):
    ctx = simulated_checkout(tmp_path, "WeeklyCraft")
    options = Options((item,), {item: 1}, True, {"mana": 0})
    before, after = (recipe(item=item, price=100, spent=n) for n in (0, 1))
    p = workshop(ctx, before, after)
    craft.visit(ctx, options)
    assert p.inputs == ["select", "open", "make", "close", "unselect"]
    assert ctx.receipt(item).status == "crafted"
    current = ctx.store.read().cycles[ctx.task]
    assert current.counts == {item: 1} and current.spent == {"mana": 100} and current.opening_mana == 1000
    restored = simulated_checkout(tmp_path, "WeeklyCraft")
    p = workshop(restored, after)
    craft.visit(restored, options)
    assert not p.inputs
    craft.visit(restored, replace(options, limits={item: 2}))
    assert "make" not in p.inputs and restored.receipt(item).status == "insufficient"


@pytest.mark.parametrize("bad", ["stock", "debit", "materials", "cost", "limit", "input", "left"])
def test_craft_incomplete_evidence_retains_intent(tmp_path, bad):
    ctx = simulated_checkout(tmp_path, "WeeklyCraft")
    before, after = recipe(), recipe(spent=1)
    p = workshop(ctx, before, after)
    if bad == "input":
        p.fresh["make"] = recipe(price=51)
    elif bad == "materials":
        after.rows = before.rows
        after.labels["material", after.box("fire")] = before.rows[0][0]
    elif bad == "debit":
        after.labels["balance"] = ("", "949", "")
    elif bad == "left":
        after.labels["title"] = before.labels["title"]
    else:
        after.labels[bad] = ("51",) if bad == "cost" else ("", "4")
    with pytest.raises(Takeover):
        craft.visit(ctx, CRAFT)
    assert p.inputs.count("make") == int(bad != "input")
    assert ctx.store.read().pending and not ctx.ledger.cycles
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        context(tmp_path, "WeeklyCraft")


def test_craft_scroll_stops_on_lost_stationary_or_inconsistent_rows():
    geometry = MANIFEST.activities["craft"].catalog["list"]
    old = (("a", 200), ("b", 310), ("c", 430))
    assert craft._advanced(old, (("a", 430), ("b", 540)), geometry)
    for new in (old, (("a", 430),), (("a", 430), ("b", 630)), (("a", 30), ("b", 140))):
        assert not craft._advanced(old, new, geometry)


def test_craft_abbreviated_wallet_allows_only_explainable_boundary_changes():
    def quote(balance, spent):
        view = recipe(balance=balance, rounded=True, spent=spent, price=50_000)
        return craft._recipe(view, "Reappraisal")

    before = quote(10, 0)
    assert before.low == 9_000_000 and before.high == 10_999_999
    for balance in (10, 9):
        craft._verify(before, quote(balance, 1))
    for balance in (11, 8):
        with pytest.raises(Takeover, match="UnverifiedCraft"):
            craft._verify(before, quote(balance, 1))


def test_unknown_craft_order_and_clock_boundary_stop_before_any_input(tmp_path):
    ctx = context(tmp_path, "WeeklyCraft")
    panel = workshop(ctx, recipe())
    with pytest.raises(Takeover, match="InvalidPriority"):
        craft.visit(ctx, Options(("Creature",), {"Creature": 1}, True))
    ctx.clock = lambda: ctx.midnight
    with pytest.raises(Takeover, match="ReinspectClock"):
        craft.visit(ctx, CRAFT)
    assert not panel.observed and not panel.inputs and not ctx.ledger.pending


@pytest.mark.parametrize("budget", [{}, {"mana": 1}, {"mana": 49}])
def test_craft_missing_or_insufficient_budget(tmp_path, budget):
    ctx = simulated_checkout(tmp_path, "WeeklyCraft")
    panel = workshop(ctx, recipe())
    craft.visit(ctx, replace(CRAFT, budgets=budget))
    assert "make" not in panel.inputs and not ctx.ledger.pending and not ctx.ledger.cycles


def test_craft_weekly_budget_survives_restart(tmp_path):
    opts = replace(CRAFT, limits={"Reappraisal": 2}, budgets={"mana": 99})
    for index in range(2):
        ctx = simulated_checkout(tmp_path, "WeeklyCraft")
        panel = workshop(ctx, recipe(spent=index), recipe(spent=index + 1))
        craft.visit(ctx, opts)
        assert panel.inputs.count("make") == 1 - index
        assert ctx.ledger.cycles[ctx.task].spent == {"mana": 50}


@pytest.mark.parametrize("field", ["cost", "material", "balance", "multipleCost"])
def test_revoked_calibration_prevents_spending(tmp_path, field, monkeypatch):
    from sw_core.exchange_plan import plan

    if field == "multipleCost":
        ctx = context(tmp_path)
        opts = Options(("HonorScroll",), {"HonorScroll": 1}, True, {"Honor": 100})
    else:
        ctx, opts = context(tmp_path, "WeeklyCraft"), CRAFT
    reads = ctx.panel.spec.reads
    monkeypatch.setitem(reads, field, msgspec.structs.replace(reads[field], calibrated=False))
    with pytest.raises(Takeover, match="UncalibratedOrder"):
        plan(ctx, opts)
    assert not ctx.panel.inputs and not ctx.ledger.pending


@pytest.mark.parametrize("revoke_at", ["intent", "input"])
def test_craft_rechecks_authorization_before_intent_and_input(tmp_path, revoke_at):
    ctx = simulated_checkout(tmp_path, "WeeklyCraft")
    panel = workshop(ctx, recipe(), recipe(spent=1))
    ctx._authorize = lambda: revoke_at == "input" and not ctx.ledger.pending
    with pytest.raises(Takeover, match="OrderAuthorizationChanged"):
        craft.visit(ctx, replace(CRAFT, budgets={"mana": 0}))
    assert "make" not in panel.inputs and not ctx.ledger.cycles
    assert bool(ctx.store.read().pending) == (revoke_at == "input")


@pytest.mark.parametrize("receipt", [{}, {"calibrated": False}, {"calibrated": 1}])
def test_weekly_craft_currently_only_checks_the_recipe(tmp_path, receipt):
    ctx = context(tmp_path, "WeeklyCraft")
    panel = workshop(ctx, recipe(), recipe(spent=1))
    panel.catalog = {**panel.catalog, "extras": {"receipt_dialog": receipt}}
    craft.visit(ctx, CRAFT)
    assert ctx.receipt("Reappraisal").status == "quoted"
    assert "make" not in panel.inputs and not ctx.ledger.pending and not ctx.ledger.cycles


@pytest.mark.parametrize(
    "domain,field",
    [
        ("exchange", "balance"),
        ("exchange", "balanceWide"),
        ("exchange", "multipleCost"),
        ("craft", "cost"),
        ("craft", "balance"),
    ],
)
def test_split_currency_tokens_cannot_create_a_larger_balance(domain, field):
    reader = MANIFEST.activities[domain].reads[field]
    assert reader.parse("2 50000") is None
