"""Each exclusive task returns one verified deadline to the host."""

from alasio.base.scheduler.task_entry import alasio_task

from sw_core import scout, special


class ScoutTasks:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("FarmSpecialMonster")
    def special(self):
        p = self.config.Special
        options = special.Options(p.Target, quote_only=True)
        self.config.inspect_exclusive("special", special.visit, options)

    @alasio_task("ScoutBattle")
    def scout(self):
        p = self.config.Scout
        options = scout.Options(p.Target, p.Hours, quote_only=True, override_luck=p.OverrideLuck)
        self.config.inspect_exclusive("scout", scout.visit, options)
