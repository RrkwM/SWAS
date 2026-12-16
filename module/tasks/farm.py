"""Each invocation returns the foreground to Alasio after one inspection."""

from alasio.base.scheduler.task_entry import alasio_task


class FarmTasks:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("FarmAmeriaLucky")
    def lucky(self):
        self.config.inspect_farm("lucky")

    @alasio_task("FarmDimension")
    def dimension(self):
        self.config.inspect_farm("dimension")

    @alasio_task("FarmEnergyDump")
    def ordinary(self):
        self.config.inspect_farm("dump")

    @alasio_task("FarmDailyGap")
    def daily_gap(self):
        self.config.inspect_farm("daily_gap")
