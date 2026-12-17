"""Clean deprecated dev probes and non-functional stub fields from v1 profiles."""


def migrate_magic(MagicShopIsland_Magic: dict, MagicShopGuild_Magic: dict):
    allowed = {"ManaBudget", "QuantityUnknownScroll"}
    for row in (MagicShopIsland_Magic, MagicShopGuild_Magic):
        for key in list(row):
            if key not in allowed:
                row.pop(key, None)


def migrate_exclusive(ScoutBattle_Scout: dict, FarmSpecialMonster_Special: dict):
    for key in ("QuoteOnly", "EnergyBudget"):
        ScoutBattle_Scout.pop(key, None)
    for key in ("QuoteOnly", "EnergyBudget", "Battles", "Fragments"):
        FarmSpecialMonster_Special.pop(key, None)


def migrate_guild(GuildNPC_GuildRival: dict, GuildSubjugation_Subjugation: dict):
    if GuildNPC_GuildRival.get("Mode") not in (None, "window", "preview"):
        GuildNPC_GuildRival["Mode"] = "window"
    GuildNPC_GuildRival.pop("DailyLimit", None)
    GuildSubjugation_Subjugation.clear()
