"""Safety of v0 -> v1 upgrades, including the old model's omitted defaults."""

import pytest
from alasio.testing.migrate import Migrate
from msgspec.msgpack import encode
from msgspecerror import load_msgpack_with_default

from module.config._migrate import v1


@pytest.mark.parametrize("quote", [{}, {"QuoteOnly": True}, {"QuoteOnly": 0}])
def test_magic_legacy_quote_is_never_a_purchase(quote):
    row = dict(quote, ManaBudget=8000, LimitMysticalScroll=3)
    v1.migrate_magic(row, {})
    assert row == {"ManaBudget": 8000}


@pytest.mark.parametrize("budget", [None, 0, -1, True, "100"])
def test_legacy_zero_or_invalid_budget_never_becomes_unlimited(budget):
    magic = dict(QuoteOnly=False, LimitEngravedScroll=3)
    weekly = dict(Spend=True, AllowHonorDevil=True, LimitHonorDevil=4)
    craft = dict(Spend=True, AllowReappraisal=True)
    if budget is not None:
        magic["ManaBudget"] = weekly["BudgetHonor"] = craft["BudgetMana"] = budget
    v1.migrate_magic({}, magic)
    v1.migrate_calendar(craft, weekly, {})
    assert magic == weekly == craft == {}


@pytest.mark.parametrize(
    "row",
    [
        {"AllowCoinPieces": True},
        {"Spend": False, "AllowCoinPieces": True},
        {"Spend": True},
        {"Spend": True, "AllowCoinPieces": False},
        {"Spend": True, "AllowCoinPieces": 1},
        {"Spend": True, "AllowCoinPieces": True, "Order": ["HonorRelic"]},
        {"Spend": True, "AllowCoinPieces": True, "Order": ["CoinPieces", "CoinPieces"]},
        {"Spend": True, "AllowCoinPieces": True, "Order": [None]},
    ],
)
def test_legacy_missing_permission_or_excluded_item_clears_limit(row):
    monthly = dict(row, BudgetCoin=100, LimitCoinPieces=3)
    v1.migrate_calendar({}, {}, monthly)
    assert "QuantityCoinPieces" not in monthly and "LimitCoinPieces" not in monthly


@pytest.mark.parametrize("role", ["backend", "worker"])
def test_native_upgrade_preserves_authorized_limits_and_currency_boundaries(role):
    with Migrate.for_file(__file__, uppath=2) as upgrade:
        upgrade.seed("MagicShopIsland", "Magic", dict(LimitUnknownScroll=8, ManaBudget=2000))
        upgrade.seed(
            "MagicShopGuild",
            "Magic",
            dict(
                QuoteOnly=False,
                ManaBudget=7000,
                LimitUnknownScroll=2,
                LimitMysticalScroll=3,
                LimitAccuracyGem=2,
                ItemOrder=["MysticalScroll", "UnknownScroll"],
            ),
        )
        upgrade.seed(
            "WeeklyCraft",
            "Craft",
            dict(Spend=True, AllowAncientReappraisal=True, LimitReappraisal=3, BudgetMana=800),
        )
        upgrade.seed(
            "ExchangeShopWeekly",
            "Weekly",
            dict(
                Spend=True,
                AllowHonorDevil=True,
                AllowHonorScroll=True,
                AllowMedalScroll=True,
                AllowGuildRainbow=True,
                LimitHonorScroll=5,
                LimitGuildEngraved=3,
                BudgetHonor=100,
                BudgetGuild=75,
            ),
        )
        upgrade.seed(
            "ExchangeShopMonthly",
            "Monthly",
            dict(
                Spend=True,
                AllowHonorRelic=True,
                AllowAncientRelic=True,
                AllowCoinPieces=True,
                BudgetCrystal=70,
                BudgetCoin=140,
                LimitCoinPieces=4,
                Order=["AncientRelic", "CoinPieces", "HonorRelic"],
            ),
        )
        report = upgrade.run(role=role)

    assert report.get_version() >= 2
    assert report.value("MagicShopIsland", "Magic") == {"ManaBudget": 2000}
    assert report.value("MagicShopGuild", "Magic") == {
        "ManaBudget": 7000,
        "QuantityUnknownScroll": 2,
    }
    assert report.value("WeeklyCraft", "Craft") == {"BudgetMana": 800, "QuantityAncientReappraisal": 1}
    assert report.value("ExchangeShopWeekly", "Weekly") == {
        "QuantityHonorDevil": 1,
        "QuantityHonorScroll": 5,
        "QuantityGuildRainbow": 1,
        "BudgetHonor": 100,
        "BudgetGuild": 75,
    }
    assert report.value("ExchangeShopMonthly", "Monthly") == {
        "Order": ["AncientRelic", "CoinPieces", "HonorRelic"],
        "QuantityAncientRelic": 1,
        "QuantityCoinPieces": 4,
        "BudgetCrystal": 70,
        "BudgetCoin": 140,
    }


def test_native_missing_migration_cannot_import_old_limit_as_a_purchase():
    with Migrate.for_file(__file__, uppath=2) as upgrade:
        report = upgrade.run()
    assert report.values() == {}
    for key, model in report.models.items():
        if model is None:
            continue
        quantities = [field for field in model.__struct_fields__ if field.startswith("Quantity")]
        if not quantities:
            continue
        row = {"Limit" + field.removeprefix("Quantity"): 9 for field in quantities}
        loaded, _ = load_msgpack_with_default(encode(row), model)
        assert all(getattr(loaded, field) == 0 for field in quantities), key
    assert report.effective("IslandHarvest", "Harvest") == {
        "CollectEnergy": True,
        "CollectMana": True,
        "CollectCrystal": True,
    }
    assert report.effective("ArenaNPC", "Rival")["MaxFights"] == 0
    assert report.effective("DailyFreebies", "Free")["Friends"]
    assert report.effective("DailyMission", "Mission")["ClaimRows"]


def test_native_existing_task_preserves_omitted_false_values_and_single_fight():
    with Migrate.for_file(__file__, uppath=2) as upgrade:
        upgrade.seed("IslandHarvest", "Scheduler", {"Enable": True})
        upgrade.seed("ArenaNPC", "Rival", {"AllowN2": True, "WingReserve": 5})
        upgrade.seed("DailyFreebies", "Free", {"Gift": True})
        upgrade.seed("DailyMission", "Mission", {"ClaimTiers": True, "EnhanceRune": True})
        report = upgrade.run()
    assert report.effective("IslandHarvest", "Scheduler")["Enable"]
    assert not any(report.effective("IslandHarvest", "Harvest").values())
    arena = report.effective("ArenaNPC", "Rival")
    assert arena["MaxFights"] == 1 and arena["WingReserve"] == 5
    assert [i for i in range(1, 10) if arena[f"AllowN{i}"]] == [2]
    free = report.effective("DailyFreebies", "Free")
    assert [k for k in free if free[k] is True] == ["Gift"]
    mission = report.effective("DailyMission", "Mission")
    assert not mission["ClaimRows"] and mission["ClaimTiers"] and mission["EnhanceRune"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Swift, right > violent", ("swift", "right", "violent")),
        ("", ("violent", "swift", "will")),
        ("will,will", ("violent", "swift", "will")),
        ("typo", ("violent", "swift", "will")),
    ],
)
def test_native_legacy_order_remains_manual_and_only_used_resources_are_collected(raw, expected):
    with Migrate.for_file(__file__, uppath=2) as upgrade:
        upgrade.seed("GuildMaze", "Maze", dict(RuneOrder=raw, DailyLamps=3))
        upgrade.seed("IslandHarvest", "Harvest", dict(AncientHours=2, DragonHours=1, ExtractorOffset="3,5"))
        report = upgrade.run()
    maze = report.effective("GuildMaze", "Maze")
    assert maze["ChestPolicy"] == "manual" and maze["RuneOrder"] == expected and maze["DailyLamps"] == 3
    assert report.effective("IslandHarvest", "Harvest") == {
        "CollectEnergy": False,
        "CollectMana": True,
        "CollectCrystal": True,
    }


@pytest.mark.parametrize("role", ["backend", "worker"])
def test_v1_to_v2_scrubs_stub_switches_and_preserves_safe_settings(role):
    with Migrate.for_file(__file__, uppath=2) as upgrade:
        upgrade.at_version(1)
        upgrade.seed(
            "MagicShopGuild",
            "Magic",
            dict(
                ItemOrder=["AccuracyGem", "UnknownScroll"],
                QuantityUnknownScroll=3,
                QuantityAccuracyGem=2,
                QuantityMysticalScroll=1,
                ManaBudget=9000,
            ),
        )
        upgrade.seed(
            "ScoutBattle",
            "Scout",
            dict(Target="Giant", Hours=4, QuoteOnly=False, EnergyBudget=300, OverrideLuck=True),
        )
        upgrade.seed(
            "FarmSpecialMonster",
            "Special",
            dict(Target="Secret", QuoteOnly=False, EnergyBudget=200, Battles=5, Fragments=40),
        )
        upgrade.seed("GuildNPC", "GuildRival", dict(Mode="battle", Targets="1,2", DailyLimit=3))
        upgrade.seed("GuildSubjugation", "Subjugation", dict(Mode="window"))
        report = upgrade.run(role=role)

    assert report.get_version() == 2
    assert report.value("MagicShopGuild", "Magic") == {"ManaBudget": 9000, "QuantityUnknownScroll": 3}
    assert report.value("ScoutBattle", "Scout") == {"Target": "Giant", "Hours": 4, "OverrideLuck": True}
    assert report.value("FarmSpecialMonster", "Special") == {"Target": "Secret"}
    assert report.value("GuildNPC", "GuildRival") == {"Targets": "1,2"}
    assert report.effective("GuildNPC", "GuildRival") == {"Mode": "window", "Targets": "1,2"}
    assert report.value("GuildSubjugation", "Subjugation") == {}
