"""Independent, opt-in foreground tasks for tower and guild PvE."""

from alasio.base.scheduler.task_entry import alasio_task

from sw_core import guild, tower


class TowerTasks:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("ToA")
    def climb(self):
        p = self.config.Tower
        order = tuple(key.lower() for key in p.TowerOrder)
        options = tower.Options(p.NormalTarget, p.HardTarget, order, p.Strategy)
        self.config.inspect_front("tower", tower.visit, options)

    @alasio_task("GuildNPC")
    def opponents(self):
        p = self.config.GuildRival
        options = guild.NpcOptions(p.Mode, p.Targets, p.DailyLimit)
        self.config.inspect_front("guild", guild.npc, options)

    @alasio_task("GuildSubjugation")
    def subjugation(self):
        options = guild.SubjugationOptions(self.config.Subjugation.Mode)
        self.config.inspect_front("guild", guild.subjugation, options)
