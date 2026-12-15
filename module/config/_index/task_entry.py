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

    def FarmAmeriaLucky(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).lucky()

    def FarmDimension(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).dimension()

    def FarmEnergyDump(self):
        from module.tasks.farm import FarmTasks
        FarmTasks(config=self.config, device=self.device).ordinary()

    def ProbeAlpha(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).alpha()

    def ProbeBeta(self):
        from module.tasks.probe import Probes
        Probes(config=self.config, device=self.device).beta()
