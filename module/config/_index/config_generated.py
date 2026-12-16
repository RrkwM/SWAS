import typing as t

from alasio.config.base import AlasioConfigBase

from .mod_entry import MOD_ENTRY

if t.TYPE_CHECKING:
    from ..exchange import exchange_model as exchange
    from ..farm import farm_model as farm
    from ..front import front_model as front
    from ..general import general_model as general
    from ..magic import magic_model as magic
    from ..probe import probe_model as probe
    from ..scout import scout_model as scout
    from ..tower import tower_model as tower


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class ConfigGenerated(AlasioConfigBase):
    """
    A generated config struct to fool IDE's type-predict and auto-complete
    """
    entry = MOD_ENTRY

    """
    ========== nav: general ==========
    """
    # ----- General -----
    Diagnostics: "general.Diagnostics"
    ResourcePolicy: "general.ResourcePolicy"
    GameDevice: "general.GameDevice"

    """
    ========== nav: front ==========
    """
    # ----- IslandHarvest -----
    # Scheduler: "alasio.SchedulerU00"
    Harvest: "front.HarvestPlan"

    # ----- ArenaNPC -----
    # Scheduler: "alasio.SchedulerU00"
    Rival: "front.RivalPlan"

    # ----- DailyFreebies -----
    # Scheduler: "alasio.SchedulerU00"
    Free: "front.FreePlan"

    # ----- WorldBoss -----
    # Scheduler: "alasio.SchedulerU00"
    Boss: "front.BossPlan"

    # ----- GuildMaze -----
    # Scheduler: "alasio.SchedulerU00"
    Maze: "front.MazePlan"

    # ----- DailyMission -----
    # Scheduler: "alasio.SchedulerU00"
    Mission: "front.MissionPlan"

    """
    ========== nav: farm ==========
    """
    # ----- FarmAmeriaLucky -----
    # Scheduler: "alasio.SchedulerU00"
    Farming: "farm.LuckyPlan"

    # ----- FarmDimension -----
    # Scheduler: "alasio.SchedulerU00"
    # Farming: "farm.DimensionPlan"

    # ----- FarmEnergyDump -----
    # Scheduler: "alasio.SchedulerU00"
    # Farming: "farm.EnergyPlan"

    # ----- FarmDailyGap -----
    # Scheduler: "alasio.SchedulerU00"
    Gap: "farm.GapPlan"

    """
    ========== nav: tower ==========
    """
    # ----- GuildNPC -----
    # Scheduler: "alasio.SchedulerU00"
    GuildRival: "tower.GuildRivalPlan"

    # ----- GuildSubjugation -----
    # Scheduler: "alasio.SchedulerU00"
    Subjugation: "tower.SubjugationPlan"

    # ----- ToA -----
    # Scheduler: "alasio.SchedulerU00"
    Tower: "tower.TowerPlan"

    """
    ========== nav: magic ==========
    """
    # ----- MagicShopIsland -----
    # Scheduler: "alasio.SchedulerU00"
    Magic: "magic.MagicPlan"

    # ----- MagicShopGuild -----
    # Scheduler: "alasio.SchedulerU00"
    # Magic: "magic.MagicGuildPlan"

    """
    ========== nav: exchange ==========
    """
    # ----- WeeklyCraft -----
    # Scheduler: "alasio.SchedulerU00"
    Craft: "exchange.WeeklyCraftPlan"

    # ----- ExchangeShopWeekly -----
    # Scheduler: "alasio.SchedulerU00"
    Weekly: "exchange.WeeklyExchangePlan"

    # ----- ExchangeShopMonthly -----
    # Scheduler: "alasio.SchedulerU00"
    Monthly: "exchange.MonthlyExchangePlan"

    """
    ========== nav: scout ==========
    """
    # ----- FarmSpecialMonster -----
    # Scheduler: "alasio.SchedulerU00"
    Special: "scout.SpecialPlan"

    # ----- ScoutBattle -----
    # Scheduler: "alasio.SchedulerU00"
    Scout: "scout.ScoutPlan"

    """
    ========== nav: probe ==========
    """
    # ----- ProbeAlpha -----
    # Scheduler: "alasio.SchedulerU00"
    Probe: "probe.Probe"

    # ----- ProbeBeta -----
    # Scheduler: "alasio.SchedulerU00"
    # Probe: "probe.ProbeSecond"
