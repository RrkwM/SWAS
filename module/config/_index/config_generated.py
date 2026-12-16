import typing as t

from alasio.config.base import AlasioConfigBase

from .mod_entry import MOD_ENTRY

if t.TYPE_CHECKING:
    from ..farm import farm_model as farm
    from ..front import front_model as front
    from ..general import general_model as general
    from ..probe import probe_model as probe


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
    ========== nav: probe ==========
    """
    # ----- ProbeAlpha -----
    # Scheduler: "alasio.SchedulerU00"
    Probe: "probe.Probe"

    # ----- ProbeBeta -----
    # Scheduler: "alasio.SchedulerU00"
    # Probe: "probe.ProbeSecond"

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
