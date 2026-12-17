"""Host lifecycle hooks required by AlasioScheduler."""

from alasio.base.scheduler.task_entry import alasio_task
from alasio.logger import logger


class Lifecycle:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("RestartGame")
    def restart_game(self):
        self.config.task_delay(server_update=True)

    @alasio_task("RestartDevice")
    def restart_device(self):
        self.config.task_delay(server_update=True)

    @alasio_task("StopGame")
    def stop_game(self):
        logger.info("Idle wait: keep game running")

    @alasio_task("StopDevice")
    def stop_device(self):
        logger.info("Idle wait: keep device connected")

    @alasio_task("GotoMain")
    def goto_main(self):
        logger.info("Idle wait: stay on current screen")
