"""Timed shop policy and evidence tests. No OCR model or device is required."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import msgspec
import pytest

from module.tasks.magic import MagicTasks
from sw_core import magic
from sw_core import magic_view as visual
from sw_core.contracts import LedgerError, Policy, Takeover
from sw_core.cycles import Order, shop_window
from sw_core.foreground import Visit
from sw_core.resources import BUNDLE, Workflow, read_manifest
from sw_core.state import StateStore

NOW = datetime(2026, 2, 12, 10, tzinfo=timezone(timedelta(hours=8)))
POLICY = Policy(20, False, False, 0, False, False, False)
SCROLL = "UnknownScroll"
GEM = "AccuracyGem"
OFFERS = ((SCROLL, 1), (GEM, 1))
PLAN = magic.Options("guild", OFFERS, False, 200)


def workflow():
    return msgspec.convert(read_manifest(BUNDLE)["activities"]["magic"], type=Workflow)


def context(root, mode="guild", policy=POLICY):
    device = SimpleNamespace(manifest=SimpleNamespace(activities={"magic": workflow()}))
    task = "MagicShop" + mode.title()
    return Visit(device, "magic", task, StateStore(root, "a"), policy, NOW)


@pytest.mark.parametrize("mode", ["island", "guild"])
def test_task_adapters_read_native_order_once_per_task(mode):
    seen = []
    p = SimpleNamespace(
        ItemOrder=[GEM, SCROLL],
        QuantityUnknownScroll=2,
        QuantityAccuracyGem=0,
        LimitAccuracyGem=5,
        LimitUnknownScroll=9,
        ManaBudget=17,
    )
    cfg = SimpleNamespace(Magic=p, inspect_front=lambda *args: seen.append(args))
    getattr(MagicTasks(config=cfg, device=None), mode)()
    assert seen == [("magic", magic.visit, magic.Options(mode, ((GEM, 0), (SCROLL, 2)), False, 17))]


@pytest.mark.parametrize(
    "options",
    [
        replace(PLAN, items=((GEM, True),)),
        replace(PLAN, items=((GEM, -1),)),
        replace(PLAN, items=((GEM, 1), (GEM, 2))),
        replace(PLAN, items=(("refresh", 1),)),
        replace(PLAN, items=[(GEM, 2)]),
        replace(PLAN, quote_only=0),
        replace(PLAN, mana_budget=True),
        replace(PLAN, mana_budget=-1),
        replace(PLAN, mode="other"),
    ],
)
def test_invalid_options_rejected_before_navigation(tmp_path, options):
    with pytest.raises(Takeover):
        magic.visit(context(tmp_path), options)


def test_default_and_unseen_products_fail_closed(tmp_path):
    ctx = context(tmp_path)
    assert magic.visit(ctx, magic.Options("guild")) == ctx.midnight
    disabled = ((SCROLL, 0), ("MysticalScroll", 1), ("EngravedScroll", 1))
    assert magic.visit(ctx, replace(PLAN, items=disabled)) == ctx.midnight
    assert not ctx.ledger.revision
    assert list(replace(PLAN, items=OFFERS[::-1]).plan(ctx.panel.spec)) == [GEM, SCROLL]
    assert list(replace(PLAN, mode="island").plan(ctx.panel.spec)) == [SCROLL]


def test_wallet_keeps_compact_display_uncertain_and_requires_the_same_secondary_balance():
    before = visual.Wallet.parse("123", "M", "1,000")
    assert (before.low, before.high) == (122_000_000, 123_999_999)
    assert before.explains(before, 3000)
    assert not before.explains(before, 2_000_000)
    assert not before.explains(before, 1_000_000)
    start = visual.Wallet.parse("816", "M", "10")
    step = visual.Wallet.parse("815", "M", "10")
    gap = visual.Wallet.parse("814", "M", "10")
    assert start.explains(step, 18_600)
    assert start.explains(step, 1_000_000)
    assert not start.explains(gap, 18_600)
    assert not start.explains(gap, 1_000_000)
    assert start.explains(gap, 1_000_001)
    assert not before.explains(replace(before, other=999), 1)
    exact = visual.Wallet.parse("12,345", None, "132")
    assert exact.low == exact.high == 12345
    assert not exact.explains(exact, 10)
    assert exact.explains(visual.Wallet(12335, 12335, 132), 10)


def test_quote_and_cumulative_limits_are_independent(tmp_path):
    ctx = context(tmp_path)
    window = shop_window(ctx, 750, 28800)
    item = Order(SCROLL, "mana", 1, 99, 1000, 1)
    assert magic._permit(ctx, window, PLAN, item)
    for denied in (
        replace(item, cost=200),
        replace(item, cost=100, balance=500),
        replace(item, currency="crystal", budget=500),
        replace(item, currency="guild", budget=500),
        replace(item, limit=0),
    ):
        assert not magic._permit(ctx, window, PLAN, denied)
    assert not magic._permit(ctx, window, replace(PLAN, quote_only=True), item)
    assert not magic._permit(ctx, window, replace(PLAN, mana_budget=98), item)
    assert not magic._current(ctx, window, 732)
    assert not magic._current(ctx, window, 3600)
    assert magic._current(ctx, window, 749)


class Board:
    """Exercise the real parsing and checkout on injected semantic observations."""

    def __init__(self, ctx, issue=None):
        self.spec = ctx.panel.spec
        self.catalog = self.spec.catalog
        self.ctx = ctx
        self.issue = issue
        self.width = 1280
        self.picked = None
        self.owned = {SCROLL: 8, GEM: 0}
        self.cost = {SCROLL: 99, GEM: 100}
        self.events = []
        self.paid = []
        self.money = 1000
        self.selected = False
        self.screen = "shelf"
        self.slot = None
        self.sold = []
        self.stands = [(x, y, 77, 20) for y in (339, 510) for x in (805, 917, 1030, 1142)]

    def go(self, target):
        assert target == "home"

    def view(self, *kinds):
        return self

    def has(self, key):
        return bool(self.boxes(key))

    def box(self, key):
        return next(iter(self.boxes(key)), None)

    def boxes(self, key):
        controls = {
            "guild_building": (785, 398, 64, 48),
            "island_building": (699, 195, 46, 38),
            "gate": (586, 251, 106, 146),
            "menu": (929, 657, 75, 49),
            "close": (1214, 39, 40, 38),
            "guild_title": (890, 34, 231, 46),
            "wallet": (812, 625, 40, 42),
            "guild_funds": (1033, 623, 40, 46),
            "hourglass": (803, 132, 28, 33),
            SCROLL: (1032, 444, 73, 60),
            GEM: (1148, 443, 66, 56),
        }
        if key == "stamped":
            return [(1032 + 112 * (i - 6), 446, 73, 44) for i in self.sold] if key != self.issue else []
        if key == SCROLL and self.issue == "pair":
            return [(1032 + 112 * (i - 6), 444, 73, 60) for i in (6, 7) if i not in self.sold]
        if self.screen == "prompt":
            controls.update(
                approve=(489, 414, 82, 51),
                decline=(708, 414, 82, 51),
                dim_mark=(1082 + 112 * (self.slot - 6), 404, 45, 38),
            )
        elif self.screen == "receipt":
            controls.update(
                ack=(339, 563, 89, 51),
                mark=(1082 + 112 * (self.slot - 6), 404, 45, 38),
            )
        elif self.picked:
            gem = self.picked == GEM
            controls.update(
                buy=(243, 506 if gem else 556, 73, 38),
                cancel=(453, 521 if gem else 569, 78, 41),
                mana=(193, 542, 27, 29) if gem else (206, 593, 27, 29),
                mark=(1082 + 112 * (self.slot - 6), 404, 45, 38),
            )
        if key == "menu" and not self.selected:
            return []
        if key == "stand":
            return self.stands
        if key == self.issue or key in self.paid or key not in controls:
            return []
        return [controls[key]] * (2 if self.issue == "double_" + key else 1)

    def match(self, key, anchor=None):
        item = self.picked
        texts = {
            "wallet": str(self.money),
            "wallet_check": str(self.money),
            "reserve": "34" if self.issue == "debit" and self.paid else "35",
            "clock": "00:15:00",
            "clock_check": "00:15:00",
            "clock_retry": "00:15:00",
            "scroll_pack": "x5",
            SCROLL: "未知召唤书 x4" if self.issue == "bundle" else "未知召唤书 x5",
            GEM: "蕴涵魔力的命中宝石",
            "gem_stat": "攻击力 +3~7%",
            "gem_members": "购买的公会成员 0/19" if self.issue != "sold" else "购买的公会成员 19/19",
        }
        if item:
            price = f"{self.cost[item]:,}"
            held = str(self.owned[item])
            texts.update(
                price_prompt=f"要用{price}魔力石购买吗?",
                price_check=f"要用{price}魔力石购买吗?",
                scroll_received="当前持有量:" + held,
                scroll_total=held,
                scroll_title=texts[SCROLL],
                gem_owned="相同宝石持有量:" + held,
                gem_count=held,
                scroll_owned="当前持有量:" + held,
                scroll_count=held,
                scroll_cost=price,
                scroll_check=price,
                gem_cost=price,
                gem_check=price,
            )
        return None if key == self.issue else self.spec.reads[key].parse(texts[key])

    def act(self, key, check=None, *, restrict=None):
        if (key == "pay" and self.issue == "change") or (key == "approve" and self.issue == "reprice"):
            self.cost[self.picked] += 1
        if check and not check(self):
            raise Takeover("ChangedInput")
        self.events.append(key)
        if key == "guild":
            self.selected = True
        if key in (SCROLL, GEM):
            assert restrict == self.box(key)
            self.picked = key
            self.slot = 6 if restrict[0] == 1032 else 7
        if key == "pay":
            assert self.ctx.store.read().pending
            self.screen = "prompt"
        if key == "approve":
            assert self.ctx.store.read().pending and self.screen == "prompt"
            self.money -= self.cost[self.picked]
            self.paid.append(self.picked)
            self.sold.append(self.slot)
            self.owned[self.picked] += 4 if self.issue == "short" else 5
        if key == "inspect":
            assert restrict in self.boxes("stamped")
            self.picked = self.paid[-1]
            self.screen = "receipt"
        if key in ("cancel", "approve", "ack"):
            self.picked = None
            self.screen = "shelf"
        if key == "open":
            return "guild"
        if key == "leave":
            self.selected = False
            assert self.picked is None and not self.ctx.ledger.pending


def board(ctx, issue=None):
    ctx.panel = Board(ctx, issue)
    return ctx.panel


@pytest.mark.parametrize(
    "issue", ["bundle", "scroll_pack", "scroll_check", "scroll_count", "mana", "double_mana"]
)
def test_bad_product_evidence_only_cancels(tmp_path, issue):
    ctx = context(tmp_path)
    ui = board(ctx, issue)
    magic.visit(ctx, PLAN)
    assert ui.events == ["guild", "open", SCROLL, "cancel", "leave"]
    assert not ctx.ledger.pending and ctx.receipt("quote_" + SCROLL).status == "unverified"


def test_priority_order_preview_and_capacity(tmp_path):
    ctx = context(tmp_path)
    ui = board(ctx)
    options = replace(PLAN, items=OFFERS[::-1], quote_only=True)
    due = magic.visit(ctx, options)
    assert due == NOW + timedelta(minutes=15)
    assert ui.events == ["guild", "open", GEM, "cancel", SCROLL, "cancel", "leave"]
    assert not ctx.ledger.pending and not ctx.ledger.cycles
    assert all(ctx.receipt("quote_" + key).status == "quoted" for key in (GEM, SCROLL))
    ui.issue = "sold"
    magic.visit(ctx, options)
    assert ctx.receipt("quote_" + GEM).status == "unverified"


@pytest.mark.parametrize(
    "issue",
    [
        "debit",
        "change",
        "short",
        "ack",
        "reprice",
        "stamped",
        "double_approve",
        "decline",
        "dim_mark",
        "scroll_total",
        "scroll_received",
        "scroll_title",
        "price_prompt",
        "price_check",
    ],
)
def test_changed_quote_or_incomplete_receipt_survives_restart(tmp_path, issue):
    ctx = context(tmp_path)
    ui = board(ctx, issue)
    with pytest.raises(Takeover):
        magic.visit(ctx, PLAN)
    paid = issue in {"debit", "short", "ack", "stamped", "scroll_total", "scroll_received", "scroll_title"}
    assert len(ui.paid) == int(paid) and ctx.ledger.pending and not ctx.ledger.cycles
    with pytest.raises(LedgerError, match="Pending"):
        context(tmp_path)


def test_revoked_shop_identity_blocks_payment(tmp_path):
    ctx = context(tmp_path)
    ui = board(ctx)
    key = ui.spec.signals["guild_title"]
    ui.spec.ocr[key] = msgspec.structs.replace(ui.spec.ocr[key], calibrated=False)
    magic.visit(ctx, replace(PLAN, items=((SCROLL, 1),), mana_budget=0))
    assert not ui.paid and not ctx.ledger.pending and not ctx.ledger.cycles


def test_no_payment_without_calibrated_delivery(tmp_path):
    ctx = context(tmp_path)
    ui = board(ctx)
    magic.visit(ctx, replace(PLAN, items=((GEM, 1),)))
    assert ui.events == ["guild", "open", GEM, "cancel", "leave"]
    assert not ui.paid and not ctx.ledger.pending and not ctx.ledger.cycles


@pytest.mark.parametrize("field", ["UnknownScroll", "price_prompt", "scroll_received", "scroll_total"])
def test_revoked_calibration_overrides_quantity_and_zero_cap(tmp_path, field):
    ctx = context(tmp_path)
    ui = board(ctx)
    reads = ui.spec.reads
    reads[field] = msgspec.structs.replace(reads[field], calibrated=False)
    magic.visit(ctx, replace(PLAN, items=((SCROLL, 1),), mana_budget=0))
    assert "pay" not in ui.events and "approve" not in ui.events
    assert not ui.paid and not ctx.ledger.pending and not ctx.ledger.cycles


def test_preview_only_offer_does_not_block_a_supported_purchase(tmp_path):
    ctx = context(tmp_path)
    ui = board(ctx)
    magic.visit(ctx, replace(PLAN, items=OFFERS[::-1], mana_budget=0))
    assert ctx.receipt("quote_" + GEM).status == "quoted"
    assert ui.events[:4] == ["guild", "open", GEM, "cancel"]
    assert ui.paid == [SCROLL]


@pytest.mark.parametrize("limit,total", [(0, 198), (197, 99), (198, 198), (200, 198)])
def test_simulated_delivery_is_atomic_and_slots_survive_reentry(tmp_path, limit, total):
    ctx = context(tmp_path)
    ui = board(ctx, "pair")
    magic.visit(ctx, replace(PLAN, items=((SCROLL, 2),), mana_budget=limit))
    cycle = ctx.ledger.cycles[ctx.task]
    assert cycle.spent == {"mana": total} and cycle.opening_mana == 1000
    assert cycle.counts[SCROLL] == total // 99 and ui.paid[0] == SCROLL
    assert ctx.receipt("slot_6").values["received"] == 13
    assert not ctx.ledger.pending
    resumed = context(tmp_path)
    again = board(resumed)
    magic.visit(resumed, replace(PLAN, items=((SCROLL, 3),)))
    assert again.events == ["guild", "open", "leave"] and resumed.ledger.cycles == ctx.ledger.cycles


def test_strict_cumulative_threshold_stops_second_item(tmp_path):
    ctx = context(tmp_path)
    ui = board(ctx, "pair")
    ui.cost[SCROLL] = 100
    magic.visit(ctx, replace(PLAN, items=((SCROLL, 2),), mana_budget=0))
    assert ui.paid == [SCROLL] and ctx.receipt("quote_" + SCROLL).status == "blocked"
    assert ctx.ledger.cycles[ctx.task].spent["mana"] == 100


@pytest.mark.parametrize("mode", ["guild", "island"])
def test_one_visible_building_is_enough_but_a_duplicate_blocks_it(tmp_path, mode):
    ctx = context(tmp_path)
    ui = board(ctx)
    name = mode + "_building"
    other = "guild" if mode == "island" else "island"
    ui.issue = other + "_building"
    box = ui.box(name)
    assert visual.pair(ui, mode) == (box, other, None)
    assert not visual.pair(ui, other)
    assert not visual.selected(ui, mode, just_picked=True)
    ui.selected = True
    assert visual.selected(ui, mode, just_picked=True)
    assert not visual.selected(ui, other, just_picked=True)
    assert not magic._open(ui, mode) and not ui.events
    x, y, w, h = box
    controls = ui.boxes
    aliases = [box, (x + 5, y + 3, w, h)]
    ui.boxes = lambda k: aliases if k == name else controls(k)
    assert visual.building(ui, mode) == box
    aliases.append((x + 15, y + 2, w, h))
    assert visual.pair(ui, mode) is None


def test_countdown_needs_two_identical_clocks_and_rejects_number_merging(tmp_path):
    ui = board(context(tmp_path))
    clocks = dict.fromkeys(ui.spec.catalog["clock_reads"], "00:04819")
    clocks.update(clock_check="00:04:19", clock_retry="00:04:19")
    ui.match = lambda key, box: ui.spec.reads[key].parse(clocks[key])
    assert visual.countdown(ui) == ("00", "04", "19")
    clocks["clock"] = "00:04:18"
    assert visual.countdown(ui) is None
    clocks["clock"] = clocks["clock_retry"] = "00:04819"
    assert visual.countdown(ui) is None
    clocks.update(clock_check="00:57846", clock_low="00:57:46", clock_high="00:57:46")
    assert visual.countdown(ui) == ("00", "57", "46")
    clocks["clock_check"] = "00:57:45"
    assert visual.countdown(ui) is None
    for bad in ("1 23", "1,2 3", "1.200", "1.20", "1,23", "00", "1,200,"):
        assert not ui.spec.reads["scroll_cost"].parse(bad)


@pytest.mark.parametrize("point", ["intent", "pay", "approve", "ack"])
def test_revoke_during_purchase_and_reconcile_completed_input(tmp_path, point):
    ctx = context(tmp_path)
    ui = board(ctx)
    original = ui.act
    allowed = point != "intent"
    ctx._authorize = lambda: allowed

    def change(key, *args, **kwargs):
        nonlocal allowed
        if key == point:
            allowed = False
        return original(key, *args, **kwargs)

    ui.act = change
    single = replace(PLAN, items=((SCROLL, 1),))
    if point == "ack":
        magic.visit(ctx, single)
        assert ui.paid == [SCROLL] and not ctx.ledger.pending
        assert ctx.ledger.cycles[ctx.task].spent == {"mana": 99}
    else:
        with pytest.raises(Takeover, match="OrderAuthorizationChanged"):
            magic.visit(ctx, single)
        assert not ui.paid and point not in ui.events
        assert bool(ctx.ledger.pending) == (point != "intent")


def test_two_adjacent_acceptable_roundings_cannot_explain_cumulative_debit(tmp_path):
    ctx = context(tmp_path)
    ui = board(ctx, "pair")
    original = ui.match
    ui.cost[SCROLL] = 18600

    def compact(key, anchor=None):
        if key in ("wallet", "wallet_check"):
            return ui.spec.reads[key].parse(f"{816 - len(ui.paid)}M")
        return original(key, anchor)

    ui.match = compact
    with pytest.raises(Takeover, match="InconsistentWallet"):
        magic.visit(ctx, replace(PLAN, items=((SCROLL, 2),), mana_budget=37200))
    assert ctx.ledger.pending and ctx.store.read().pending
    assert ctx.ledger.cycles[ctx.task].spent == {"mana": 18600}


@pytest.mark.parametrize("changed", [8, 18])
def test_next_offer_must_continue_at_the_verified_stock(tmp_path, changed):
    ctx = context(tmp_path)
    ui = board(ctx, "pair")
    original = ui.act

    def reset(key, *args, **kwargs):
        result = original(key, *args, **kwargs)
        if key == "ack":
            ui.owned[SCROLL] = changed
        return result

    ui.act = reset
    magic.visit(ctx, replace(PLAN, items=((SCROLL, 2),), mana_budget=198))
    assert ui.events[-2:] == ["cancel", "leave"]
    assert ui.paid == [SCROLL] and not ctx.ledger.pending
    assert ctx.receipt("slot_6").values["received"] == 13
    assert ctx.ledger.cycles[ctx.task].spent == {"mana": 99}
