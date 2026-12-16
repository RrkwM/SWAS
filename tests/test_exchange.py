"""Calendar segregation, priority, shelf identity, quantities and atomic settlement."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
import yaml

from module.tasks.exchange import ExchangeTasks
from sw_core import craft, exchange
from sw_core.contracts import LedgerError, Takeover
from sw_core.exchange_plan import Options, plan
from sw_core.exchange_shelf import _shifted, counter, offer
from sw_core.resources import BUNDLE
from tests.test_exchange_support import MANIFEST, NOW, Screen, context, simulated_checkout


def shelf(used=0, balance=935, quota=8, cost=45, currency="Honor", key="book", period="weekly"):
    v = Screen("exchange", "shelf")
    cat = v.spec.catalog
    v.controls.update(selected=[(69, 445, 76, 42)], exit=[(1205, 2, 45, 48)], card=[(236, 174, 41, 39)])
    v.controls.update({"on" + currency: [(284, 94, 120, 34)], "wallet" + currency: [(379, 621, 34, 42)]})
    v.labels.update(
        title=(cat["titles"][key],),
        quota=("", cat["period"][period], str(used), str(quota)),
        pack=("", "1"),
        balance=(str(balance),),
        balanceWide=(str(balance),),
        price=(str(cost),),
    )
    if quota > used:
        v.controls.update({key: [(265, 260, 79, 68)], "coin" + currency: [(439, 315, 33, 38)]})
    else:
        v.controls.update(sold=[(446, 317, 83, 33)])
    return v


def dialog(left=8, cost=45, quantity=1, currency="Honor", key="book", layout="multiple"):
    view = Screen("exchange", layout)
    name = view.spec.catalog["titles"][key]
    fields = view.spec.catalog["quoteFields"][layout]
    view.labels.update({fields["title"]: ("", name, "1"), fields["cost"]: ("", str(cost))})
    if layout == "multiple":
        view.controls.update(
            sliderCross=[(864, 74, 36, 20)], slider=[(455, 496, 26, 43)], purchase=[(667, 593, 62, 29)]
        )
        view.controls["pay" + currency] = [(554, 585, 39, 46)]
        view.labels.update(units=("", str(quantity), str(left)), stock=("", "7", None))
    else:
        view.controls.update(cross=[(864, 111, 36, 35)], purchase=[(674, 541, 62, 29)])
        view.controls["pay" + currency] = [(549, 534, 37, 46)]
        view.background.add("noStock")
    return view


def route(ctx, before, quote, after, icon="book"):
    island = Screen("exchange", "island")
    island.controls["shop"] = [(1181, 669, 66, 32)]
    p = ctx.panel
    p.transitions = {
        "shop": (island, before),
        icon: (before, quote),
        "cancel" + quote.kind: (quote, before),
        "buy" + quote.kind: (quote, after),
        "exit": (after, island),
    }
    return p


@pytest.mark.parametrize("key", ["pack", "title", "quota", "price", "balance", "balanceWide"])
def test_missing_or_ambiguous_fields_cannot_select(key):
    v = shelf()
    assert offer(v, "HonorScroll")
    del v.labels[key]
    assert offer(v, "HonorScroll") is None


def test_card_identity_and_currency_fail_closed():
    for v in (shelf(period="monthly"), shelf(used=10), shelf(currency="Medal")):
        assert not offer(v, "HonorScroll")
    for key in ("coinGuild", "prism", "sold"):
        v = shelf()
        v.controls[key] = [(407, 314, 31, 32)]
        assert not offer(v, "HonorScroll")
    v = shelf()
    v.controls["book"] = [(659, 261, 79, 68)]
    assert not offer(v, "HonorScroll")
    v = shelf()
    v.controls["book"] *= 2
    with pytest.raises(Takeover, match="AmbiguousOffer"):
        offer(v, "HonorScroll")
    v = shelf()
    v.labels["balanceWide"] = ("932",)
    assert not offer(v, "HonorScroll")


def test_conflicting_counter_wallet_or_misaligned_price_cannot_pay():
    for key in ("onMedal", "tabHonor"):
        v = shelf()
        v.controls[key] = v.controls["onHonor"]
        with pytest.raises(Takeover, match="AmbiguousCounter"):
            offer(v, "HonorScroll")
    for key, icon in (
        ("walletMedal", (379, 621, 34, 42)),
        ("walletHonor", (738, 621, 34, 42)),
        ("coinHonor", (439, 335, 33, 38)),
        ("coinHonor", (836, 315, 33, 38)),
    ):
        v = shelf()
        v.controls[key] = [icon]
        assert not offer(v, "HonorScroll")
    v = shelf(balance=5)
    v.labels["balanceShort"] = ("8",)
    assert not offer(v, "HonorScroll")
    v.labels["balanceShort"] = ("5",)
    assert offer(v, "HonorScroll").balance == 5


def test_obstructed_or_stationary_tab_strip_cannot_spend(tmp_path):
    p = context(tmp_path).panel
    v = shelf()
    v.controls["pivot"] = v.controls["tabGuild"] = [(901, 94, 86, 34)]
    p.views["shelf"] = v
    p.transitions["later"] = (v, v)
    assert not counter(p, "Coin")
    assert p.inputs == ["later"]
    v.controls["tabMedal"] = [(990, 95, 130, 33)]
    assert not counter(p, "Medal")
    assert not counter(p, "Tower") and not counter(p, "League")
    assert p.inputs == ["later"]


@pytest.mark.parametrize(
    "bad",
    [
        dict(quantity=2),
        dict(cost=44),
        dict(currency="Medal"),
        dict(left=7),
        dict(key="rainbow"),
        dict(layout="single"),
    ],
)
def test_quote_mismatch(bad):
    before = offer(shelf(), "HonorScroll")
    assert exchange._quote(dialog(), before)
    assert not exchange._quote(dialog(**bad), before)


def test_holder_slider_and_confirmation_geometry():
    before = offer(shelf(), "HonorScroll")
    for key in ("stock", "units"):
        v = dialog()
        del v.labels[key]
        assert not exchange._quote(v, before)
    for key in ("purchase", "sliderCross", "slider", "payHonor"):
        v = dialog()
        v.controls[key] = [(113, 54, 38, 26)]
        assert not exchange._quote(v, before)
    v = dialog()
    v.controls["payMedal"] = v.controls["payHonor"]
    assert not exchange._quote(v, before)
    v = dialog()
    v.labels["multipleTitle"] = ("", v.labels["multipleTitle"][1], "10")
    assert not exchange._quote(v, before)


def test_unambiguous_single_requires_exhaustible_pack():
    view = dialog(key="devil", layout="single")
    assert exchange._quote(view, offer(shelf(key="devil", quota=1), "HonorDevil"))
    assert not exchange._quote(view, offer(shelf(key="devil", quota=2), "HonorDevil"))
    view.background.clear()
    assert not exchange._quote(view, offer(shelf(key="devil", quota=1), "HonorDevil"))


@pytest.mark.parametrize("budget", [0, 999])
def test_uncalibrated_delivery_cancels_even_with_authorized_units(tmp_path, budget):
    ctx = context(tmp_path)
    p = route(ctx, shelf(), dialog(), shelf(1, 890))
    options = Options(("HonorScroll",), {"HonorScroll": 5}, True, {"Honor": budget})
    assert exchange.visit(ctx, options) == NOW.replace(hour=0) + timedelta(days=1)
    assert p.inputs == ["shop", "book", "cancelmultiple", "exit"]
    assert ctx.receipt("HonorScroll").status == "quoted"
    assert not ctx.ledger.pending and not ctx.ledger.cycles


def test_missing_currency_grant_never_treated_as_unlimited(tmp_path):
    ctx = simulated_checkout(tmp_path)
    p = route(ctx, shelf(), dialog(), shelf(1, 890))
    exchange.visit(ctx, Options(("HonorScroll",), {"HonorScroll": 5}, True, {}))
    assert p.inputs == ["shop", "exit"] and ctx.receipt("HonorScroll").status == "insufficient"


def test_mismatch_cancels_and_stops_priority(tmp_path):
    ctx = context(tmp_path)
    p = route(ctx, shelf(), dialog(quantity=3), shelf(1, 890))
    items = ("HonorScroll", "HonorDevil")
    exchange.visit(ctx, Options(items, dict.fromkeys(items, 1), True, {"Honor": 999}))
    assert p.inputs == ["shop", "book", "cancelmultiple", "exit"]
    assert ctx.receipt("HonorScroll").status == "mismatch"
    assert not ctx.ledger.pending and not ctx.receipt("HonorDevil")


def test_budget_exhaustion_never_downgrades(tmp_path):
    ctx = simulated_checkout(tmp_path)
    p = route(ctx, shelf(), dialog(), shelf(1, 890))
    items = ("HonorScroll", "HonorDevil")
    exchange.visit(ctx, Options(items, dict.fromkeys(items, 1), True, {"Honor": 44}))
    assert p.inputs == ["shop", "exit"]
    assert not ctx.ledger.cycles and not ctx.receipt("HonorDevil")


def test_purchase_receipt_prevents_repurchase_after_restart(tmp_path):
    ctx = simulated_checkout(tmp_path)
    p = route(ctx, shelf(), dialog(), shelf(1, 890))
    options = Options(("HonorScroll",), {"HonorScroll": 1}, True, {"Honor": 45})
    exchange.visit(ctx, options)
    assert p.inputs == ["shop", "book", "buymultiple", "exit"]
    cycle = ctx.store.read().cycles[ctx.task]
    assert cycle.spent == {"Honor": 45} and cycle.counts == {"HonorScroll": 1}
    assert not ctx.ledger.pending
    restored = simulated_checkout(tmp_path)
    exchange.visit(restored, options)
    assert not restored.panel.inputs
    p = route(restored, shelf(1, 890), dialog(left=7), shelf(2, 845))
    exchange.visit(restored, replace(options, limits={"HonorScroll": 2}))
    assert p.inputs == ["shop", "exit"]
    assert plan(context(tmp_path, now=NOW + timedelta(days=1)), options)[1] == {"HonorScroll": 1}


def test_week_and_month_never_share_limits_or_honor_budget(tmp_path):
    weekly = simulated_checkout(tmp_path)
    route(weekly, shelf(), dialog(), shelf(1, 890))
    exchange.visit(weekly, Options(("HonorScroll",), {"HonorScroll": 1}, True, {"Honor": 0}))
    monthly = simulated_checkout(tmp_path, "ExchangeShopMonthly")
    quote = dialog(key="relic")
    quote.background.add("noStock")
    quote.labels.pop("stock")
    spec = {"key": "relic", "period": "monthly"}
    p = route(monthly, shelf(balance=890, **spec), quote, shelf(1, 845, **spec), "relic")
    options = Options(("HonorRelic",), {"HonorRelic": 1}, True, {"Honor": 0})
    assert exchange.visit(monthly, options) == NOW.replace(year=2027, month=1, day=1, hour=0)
    assert p.inputs == ["shop", "relic", "buymultiple", "exit"]
    cycles = monthly.store.read().cycles
    assert cycles[monthly.task].spent == cycles[weekly.task].spent == {"Honor": 45}
    assert cycles[monthly.task].counts == {"HonorRelic": 1}
    assert cycles[weekly.task].counts == {"HonorScroll": 1}
    assert not plan(context(tmp_path, monthly.task, NOW + timedelta(days=1)), options)[1]


def test_cancel_must_return_to_unchanged_shelf(tmp_path):
    ctx = context(tmp_path)
    p = route(ctx, shelf(), dialog(), shelf(1, 890))
    p.transitions["cancelmultiple"] = (dialog(), shelf(1, 890))
    with pytest.raises(Takeover, match="ExchangeChanged"):
        exchange.visit(ctx, Options(("HonorScroll",), {"HonorScroll": 1}))
    assert p.inputs == ["shop", "book", "cancelmultiple"]
    assert not ctx.ledger.cycles and not ctx.ledger.receipts


@pytest.mark.parametrize("mutation", ["price", "debit", "quota", "count", "input"])
def test_ambiguous_order_retains_intent(tmp_path, mutation):
    ctx = simulated_checkout(tmp_path)
    after = shelf(1, 890)
    p = route(ctx, shelf(), dialog(), after)
    if mutation == "price":
        after.labels["price"] = ("47",)
    elif mutation == "debit":
        after.labels.update(balance=("891",), balanceWide=("891",))
    elif mutation == "input":
        p.fresh["buymultiple"] = dialog(cost=450)
    else:
        after.labels["quota"] = (
            "",
            after.labels["quota"][1],
            "1" if mutation == "quota" else "0",
            "9" if mutation == "quota" else "8",
        )
    with pytest.raises(Takeover):
        exchange.visit(ctx, Options(("HonorScroll",), {"HonorScroll": 1}, True, {"Honor": 45}))
    assert ctx.store.read().pending and not ctx.store.read().cycles
    assert p.inputs.count("buymultiple") == int(mutation != "input")
    with pytest.raises(LedgerError, match="PendingConfirmation"):
        context(tmp_path)


def test_sold_stamp_and_identity_required():
    before = offer(shelf(7), "HonorScroll")
    after = offer(shelf(8, 890), "HonorScroll", previous=before)
    exchange._verify(before, after)
    missing = shelf(8, 890)
    missing.controls.pop("sold")
    assert not offer(missing, "HonorScroll", previous=before)
    with pytest.raises(Takeover):
        exchange._verify(before, replace(after, currency="Medal"))


def test_overlap_uses_direction_progress_and_unique_shift():
    cfg = MANIFEST.activities["exchange"].catalog["geometry"]
    sample = (("alpha", 705), ("beta", 1090))
    assert _shifted(sample, (("alpha", 405), ("beta", 790)), 1, cfg)
    for later in [sample, (("alpha", 905),), (("gamma", 250),), (("alpha", 405), ("beta", 550))]:
        assert not _shifted(sample, later, 1, cfg)


def test_heading_jitter_never_authorizes_changed_cards_or_movement():
    from sw_core.exchange_shelf import _stationary

    cfg = MANIFEST.activities["exchange"].catalog["geometry"]
    original = (("A", 338), ("B", 500))
    assert _stationary(original, (("A", 339), ("B", 499)), cfg)
    for changed in ((), (("A", 338),), (("C", 338), ("B", 500)), (("A", 358), ("B", 520))):
        assert not _stationary(original, changed, cfg)
    assert not _stationary((), (), cfg)
    assert not _stationary(original, (("A", 352), ("B", 514)), {**cfg, "jitter": 50})


def test_host_order_and_disabled_defaults():
    directory = BUNDLE.parents[1] / "module/config/exchange"
    args = yaml.safe_load((directory / "exchange.args.yaml").read_text(encoding="utf8"))
    for model in args.values():
        values = model["args"]
        assert values["Order"]["dt"] == "filter-order"
        assert "Spend" not in values and not any(k.startswith(("Allow", "Limit")) for k in values)
        for key in values["Order"]["option"]:
            assert values["Quantity" + key] == {"value": 0, "ge": 0}
        assert all(v["value"] == 0 for k, v in values.items() if k.startswith("Budget"))
    calls = []
    weekly = SimpleNamespace(
        Order=("HonorScroll", "HonorDevil"),
        QuantityHonorScroll=0,
        LimitHonorScroll=5,
        QuantityHonorDevil=2,
        BudgetHonor=0,
        BudgetGuild=0,
        BudgetMedal=0,
    )
    monthly = SimpleNamespace(
        Order=("CoinPieces",),
        QuantityCoinPieces=1,
        LimitCoinPieces=7,
        BudgetHonor=0,
        BudgetCrystal=100,
        BudgetCoin=0,
    )
    recipes = SimpleNamespace(Order=("Reappraisal",), QuantityReappraisal=3, LimitReappraisal=5, BudgetMana=0)
    cfg = SimpleNamespace(
        Weekly=weekly, Monthly=monthly, Craft=recipes, inspect_front=lambda *args: calls.append(args)
    )
    tasks = ExchangeTasks(cfg, None)
    tasks.weekly()
    tasks.monthly()
    tasks.craft()
    assert calls == [
        (
            "exchange",
            exchange.visit,
            Options(
                weekly.Order, {"HonorScroll": 0, "HonorDevil": 2}, True, {"Honor": 0, "Medal": 0, "Guild": 0}
            ),
        ),
        (
            "exchange",
            exchange.visit,
            Options(monthly.Order, {"CoinPieces": 1}, True, {"Honor": 0, "Crystal": 100, "Coin": 0}),
        ),
        ("craft", craft.visit, Options(recipes.Order, {"Reappraisal": 3}, True, {"mana": 0})),
    ]


@pytest.mark.parametrize("revoke_at", ["intent", "input"])
def test_exchange_rechecks_authorization_before_intent_and_input(tmp_path, revoke_at):
    ctx = simulated_checkout(tmp_path)
    p = route(ctx, shelf(), dialog(), shelf(1, 890))
    ctx._authorize = lambda: revoke_at == "input" and not ctx.ledger.pending
    with pytest.raises(Takeover, match="OrderAuthorizationChanged"):
        exchange.visit(ctx, Options(("HonorScroll",), {"HonorScroll": 1}, True, {"Honor": 0}))
    assert "buymultiple" not in p.inputs and not ctx.ledger.cycles
    assert bool(ctx.store.read().pending) == (revoke_at == "input")


def test_zero_limit_or_revoked_item_skips_before_navigation(tmp_path):
    ctx = simulated_checkout(tmp_path)
    panel = ctx.panel
    items = panel.catalog["items"].copy()
    items["HonorScroll"] = {**items["HonorScroll"], "calibrated": False}
    panel.catalog = {**panel.catalog, "items": items}
    choices = {"HonorScroll": 1, "HonorDevil": 0}
    exchange.visit(ctx, Options(tuple(choices), choices, True, {"Honor": 0}))
    assert not panel.inputs and not panel.observed and not ctx.ledger.pending


@pytest.mark.parametrize(
    "bad",
    [
        Options(("HonorRelic",)),
        Options(("HonorDevil", "HonorDevil")),
        Options(("Tower",)),
        Options(("HonorDevil",), {"HonorDevil": True}),
        Options((), {"HonorScroll": 1}),
        Options((), {}, 1),
        Options((), {}, True, {"Coin": 1}),
    ],
)
def test_reject_ambiguous_parameters(tmp_path, bad):
    ctx = context(tmp_path)
    with pytest.raises(Takeover, match="InvalidPriority"):
        exchange.visit(ctx, bad)
    assert not ctx.panel.inputs


def test_calendar_follows_bound_owner_only(tmp_path):
    ctx = context(tmp_path)
    options = Options(("HonorScroll",), {"HonorScroll": 2})
    original = ctx.task
    ctx.task = "OtherVisit"
    with pytest.raises(Takeover, match="InvalidPriority"):
        plan(ctx, options)
    ctx.panel.catalog = {**ctx.panel.catalog, "schedules": {ctx.task: "weekly"}}
    assert plan(ctx, options)[1] == options.limits
    ctx.task = original
    with pytest.raises(Takeover, match="InvalidPriority"):
        plan(ctx, options)
    assert not ctx.panel.inputs


@pytest.mark.parametrize("hour", [8, 23])
def test_unreadable_counter_rechecks_before_deadline_without_reserving(tmp_path, hour):
    now = NOW.replace(hour=hour, minute=50)
    ctx = context(tmp_path, now=now)
    missing = shelf()
    del missing.labels["price"]
    p = route(ctx, missing, dialog(), missing)
    options = Options(("HonorScroll",), {"HonorScroll": 1}, True, {"Honor": 45})
    due = exchange.visit(ctx, options)
    assert due == min(ctx.midnight, now + timedelta(minutes=p.catalog["recheck_minutes"]))
    assert ctx.receipt("HonorScroll").due == int(due.timestamp())
    assert p.inputs == ["shop", "exit"]
    assert not ctx.ledger.pending and not ctx.ledger.cycles


@pytest.mark.parametrize("restored", [20, 200])
def test_switching_items_cannot_restore_currency_spent_during_the_visit(tmp_path, restored):
    ctx = simulated_checkout(tmp_path)
    item = dict(key="devil", quota=1, cost=180)
    p = route(
        ctx,
        shelf(balance=200, **item),
        dialog(key="devil", layout="single", cost=180),
        shelf(1, 20, **item),
        "devil",
    )
    view = p.view
    new_shelf = shelf(balance=restored, cost=75)
    reads = 0

    def advance(*names):
        nonlocal reads
        if "shelf" in names and "buysingle" in p.inputs:
            reads += 1
            if reads > 1:
                return new_shelf
        return view(*names)

    p.view = advance
    items = ("HonorDevil", "HonorScroll")
    options = Options(items, dict.fromkeys(items, 1), True, {"Honor": 255})
    if restored == 200:
        with pytest.raises(Takeover, match="InconsistentExchangeBalance"):
            exchange.visit(ctx, options)
    else:
        exchange.visit(ctx, options)
        assert ctx.receipt("HonorScroll").status == "insufficient"
    assert "book" not in p.inputs and p.inputs.count("buysingle") == 1
    assert ctx.ledger.cycles[ctx.task].spent == {"Honor": 180} and not ctx.ledger.pending
