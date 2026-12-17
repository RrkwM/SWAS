"""Upgrade sparse v0 rows. The old model omitted every field equal to its default."""


def _positive(value):
    return type(value) is int and value > 0


def _purchases(row, budgets, *, magic=False):
    # Quantity has a fresh storage key. Even a skipped migration cannot turn an old
    # quote limit into permission to pay. Never carry a quantity outside the old order.
    enabled = row.get("QuoteOnly") is False if magic else row.get("Spend") is True
    key = "ItemOrder" if magic else "Order"
    order = row.get(key, list(budgets))
    updated = {name: row[name] for name in budgets.values() if _positive(row.get(name))}
    if (
        isinstance(order, list)
        and all(isinstance(item, str) and item in budgets for item in order)
        and len(set(order)) == len(order)
    ):
        if order != list(budgets):
            updated[key] = order
        for item in order:
            limit = row.get("Limit" + item, 0 if magic else 1)
            allowed = magic or row.get("Allow" + item) is True
            if enabled and allowed and budgets[item] in updated and _positive(limit):
                updated["Quantity" + item] = limit
    row.clear()
    row.update(updated)


def migrate_magic(MagicShopIsland_Magic: dict, MagicShopGuild_Magic: dict):
    items = ("UnknownScroll", "MysticalScroll", "EngravedScroll", "AccuracyGem")
    allowed = {"ManaBudget", "QuantityUnknownScroll"}
    for row in (MagicShopIsland_Magic, MagicShopGuild_Magic):
        _purchases(row, dict.fromkeys(items, "ManaBudget"), magic=True)
        for key in list(row):
            if key not in allowed:
                row.pop(key, None)


def migrate_calendar(
    WeeklyCraft_Craft: dict, ExchangeShopWeekly_Weekly: dict, ExchangeShopMonthly_Monthly: dict
):
    _purchases(
        WeeklyCraft_Craft,
        {"Reappraisal": "BudgetMana", "AncientReappraisal": "BudgetMana"},
    )
    _purchases(
        ExchangeShopWeekly_Weekly,
        {
            "HonorDevil": "BudgetHonor",
            "HonorScroll": "BudgetHonor",
            "MedalScroll": "BudgetMedal",
            "GuildRainbow": "BudgetGuild",
            "GuildEngraved": "BudgetGuild",
        },
    )
    _purchases(
        ExchangeShopMonthly_Monthly,
        {"HonorRelic": "BudgetHonor", "AncientRelic": "BudgetCrystal", "CoinPieces": "BudgetCoin"},
    )


def migrate_maze(GuildMaze_Maze: dict):
    # A text preference never opts a player into automatic reward collection.
    GuildMaze_Maze.pop("ChestPolicy", None)
    raw = GuildMaze_Maze.pop("RuneOrder", None)
    if not isinstance(raw, str):
        return
    keys = [item.strip().lower() for item in raw.replace(">", ",").split(",")]
    allowed = {"violent", "swift", "will", "left", "middle", "right"}
    if len(set(keys)) == len(keys) and set(keys) <= allowed and keys != ["violent", "swift", "will"]:
        GuildMaze_Maze["RuneOrder"] = keys


def migrate_harvest(IslandHarvest_Scheduler: dict, IslandHarvest_Harvest: dict):
    # A running task may have no saved hours at all. Only untouched, disabled
    # plans can take all three new defaults without changing the current schedule.
    row = IslandHarvest_Harvest
    if not row and IslandHarvest_Scheduler.get("Enable") is not True:
        return
    groups = {
        "CollectEnergy": ("Extractor",),
        "CollectMana": ("Fountain", "Ancient", "Forest"),
        "CollectCrystal": ("Mine", "Giant", "Dragon"),
    }
    old = row.copy()
    row.clear()
    for option, names in groups.items():
        hours = (old.get(name + "Hours") for name in names)
        if not any(_positive(n) and n <= 24 for n in hours):
            row[option] = False


def _keep_selections(row, options):
    # True is now the default, so store only the old unselected options.
    for key in options:
        if row.pop(key, None) is not True:
            row[key] = False


def migrate_front(
    ArenaNPC_Scheduler: dict,
    ArenaNPC_Rival: dict,
    DailyFreebies_Scheduler: dict,
    DailyFreebies_Free: dict,
    DailyMission_Scheduler: dict,
    DailyMission_Mission: dict,
):
    if ArenaNPC_Rival or ArenaNPC_Scheduler.get("Enable") is True:
        _keep_selections(ArenaNPC_Rival, (f"AllowN{n}" for n in range(1, 10)))
        count = ArenaNPC_Rival.get("MaxFights")
        if not _positive(count) or count > 9:
            ArenaNPC_Rival["MaxFights"] = 1
    if DailyFreebies_Free or DailyFreebies_Scheduler.get("Enable") is True:
        _keep_selections(DailyFreebies_Free, ("Wish", "Gift", "Rift", "Friends", "Guild", "Rewards"))
    if DailyMission_Mission or DailyMission_Scheduler.get("Enable") is True:
        _keep_selections(DailyMission_Mission, ("ClaimRows", "ClaimTiers"))
