"""Timed shop plans are resolved from the active Alasio task."""

from alasio.base.scheduler.task_entry import alasio_task

from sw_core import magic


class MagicTasks:
    def __init__(self, config, device):
        self.config = config

    def _visit(self, mode):
        plan = self.config.Magic
        items = tuple((item, getattr(plan, "Quantity" + item)) for item in plan.ItemOrder)
        options = magic.Options(mode, items, quote_only=False, mana_budget=plan.ManaBudget)
        self.config.inspect_front("magic", magic.visit, options)

    @alasio_task("MagicShopIsland")
    def island(self):
        self._visit("island")

    @alasio_task("MagicShopGuild")
    def guild(self):
        self._visit("guild")
