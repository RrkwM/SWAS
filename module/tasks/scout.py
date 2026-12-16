"""Each exclusive task returns one verified deadline to the host."""

from alasio.base.scheduler.task_entry import alasio_task

from sw_core import scout, special


class ScoutTasks:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("FarmSpecialMonster")
    def special(self):
        p = self.config.Special
        options = special.Options(p.Target, p.QuoteOnly, p.EnergyBudget, p.Battles, p.Fragments)
        self.config.inspect_exclusive("special", special.visit, options)

    @alasio_task("ScoutBattle")
    def scout(self):
        p = self.config.Scout
        options = scout.Options(p.Target, p.Hours, p.QuoteOnly, p.OverrideLuck, p.EnergyBudget)
        self.config.inspect_exclusive("scout", scout.visit, options)
