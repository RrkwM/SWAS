import typing as t

from alasio.config.base import AlasioConfigBase

from .mod_entry import MOD_ENTRY

if t.TYPE_CHECKING:
    from ..farm import farm_model as farm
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
