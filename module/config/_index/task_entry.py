from alasio.base.scheduler.scheduler import AlasioScheduler


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class TaskEntryGenerated(AlasioScheduler):
    """
    Task entry functions, generated from @alasio_task() markers
    """

    def GotoMain(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).goto_main()

    def RestartDevice(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).restart_device()

    def RestartGame(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).restart_game()

    def StopDevice(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).stop_device()

    def StopGame(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).stop_game()

    """
    ========== normal tasks ==========
    """

    def ArenaNPC(self):
        from module.tasks.front import ForegroundTasks
        ForegroundTasks(config=self.config, device=self.device).arena()

    def DailyFreebies(self):
        from module.tasks.front import ForegroundTasks
        ForegroundTasks(config=self.config, device=self.device).freebies()

    def DailyMission(self):
        from module.tasks.front import ForegroundTasks
        ForegroundTasks(config=self.config, device=self.device).mission()

    def ExchangeShopMonthly(self):
        from module.tasks.exchange import ExchangeTasks
        ExchangeTasks(config=self.config, device=self.device).monthly()

    def ExchangeShopWeekly(self):
        from module.tasks.exchange import ExchangeTasks
        ExchangeTasks(config=self.config, device=self.device).weekly()

    def FarmAmeriaLucky(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).lucky()

    def FarmDailyGap(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).daily_gap()

    def FarmDimension(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).dimension()

    def FarmEnergyDump(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).ordinary()

    def FarmSpecialMonster(self):
        from module.tasks.scout import ScoutTasks
        ScoutTasks(config=self.config, device=self.device).special()

    def GuildMaze(self):
        from module.tasks.front import ForegroundTasks
        ForegroundTasks(config=self.config, device=self.device).maze()

    def GuildNPC(self):
        from module.tasks.tower import TowerTasks
        TowerTasks(config=self.config, device=self.device).opponents()

    def GuildSubjugation(self):
        from module.tasks.tower import TowerTasks
        TowerTasks(config=self.config, device=self.device).subjugation()

    def IslandHarvest(self):
        from module.tasks.front import ForegroundTasks
        ForegroundTasks(config=self.config, device=self.device).harvest()

    def MagicShopGuild(self):
        from module.tasks.magic import MagicTasks
        MagicTasks(config=self.config, device=self.device).guild()

    def MagicShopIsland(self):
        from module.tasks.magic import MagicTasks
        MagicTasks(config=self.config, device=self.device).island()

    def ProbeAlpha(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).alpha()

    def ProbeBeta(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).beta()

    def ScoutBattle(self):
        from module.tasks.scout import ScoutTasks
        ScoutTasks(config=self.config, device=self.device).scout()

    def ToA(self):
        from module.tasks.tower import TowerTasks
        TowerTasks(config=self.config, device=self.device).climb()

    def WeeklyCraft(self):
        from module.tasks.exchange import ExchangeTasks
        ExchangeTasks(config=self.config, device=self.device).craft()

    def WorldBoss(self):
        from module.tasks.front import ForegroundTasks
        ForegroundTasks(config=self.config, device=self.device).boss()
