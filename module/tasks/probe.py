"""Offline fixtures for the host. No game tasks are registered in Phase 0."""

from datetime import timedelta

from alasio.base.scheduler.task_entry import alasio_task
from alasio.base.timer import getnow
from alasio.logger import logger


class Probes:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("ProbeAlpha")
    def alpha(self):
        self._report()

    @alasio_task("ProbeBeta")
    def beta(self):
        self._report()

    def _report(self):
        options = self.config.Diagnostics
        now = getnow()
        fields = {
            "Clock": now.strftime("%H:%M:%S"),
            "Interval": f"{options.IntervalMinutes} min",
            "Name": self.config.task,
        }
        logger.info(f"SWAS offline / {self.config.task}")
        if options.Details:
            logger.info(" | ".join(fields[key] for key in options.OutputOrder))
        target = now + timedelta(minutes=options.IntervalMinutes)
        if self.config.Probe.LogNextRun:
            logger.info(f"Next offline probe {target:%H:%M:%S}")
        self.config.task_delay(target=target)
        self.config.task_stop()

    @alasio_task("RestartGame")
    def restart_game(self):
        self.config.task_delay(server_update=True)

    @alasio_task("RestartDevice")
    def restart_device(self):
        self.config.task_delay(server_update=True)

    @alasio_task("StopGame")
    def stop_game(self):
        logger.info("Offline / StopGame ignored")

    @alasio_task("StopDevice")
    def stop_device(self):
        logger.info("Offline / StopDevice ignored")

    @alasio_task("GotoMain")
    def goto_main(self):
        logger.info("Offline / GotoMain ignored")
