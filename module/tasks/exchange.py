"""Single-threaded host bindings for the three independently scheduled plans."""

from alasio.base.scheduler.task_entry import alasio_task

from sw_core import craft, exchange
from sw_core.exchange_plan import Options


def _options(group, currencies=()):
    order = tuple(group.Order)
    limits = {
        item: getattr(group, "Limit" + item) for item in order if getattr(group, "Allow" + item) is True
    }
    budgets = {key: getattr(group, "Budget" + key) for key in currencies}
    if not currencies:
        budgets["mana"] = group.BudgetMana
    return Options(order, limits, group.Spend, budgets)


class ExchangeTasks:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("WeeklyCraft")
    def craft(self):
        self.config.inspect_front("craft", craft.visit, _options(self.config.Craft))

    @alasio_task("ExchangeShopWeekly")
    def weekly(self):
        options = _options(self.config.Weekly, ("Honor", "Medal", "Guild"))
        self.config.inspect_front("exchange", exchange.visit, options)

    @alasio_task("ExchangeShopMonthly")
    def monthly(self):
        options = _options(self.config.Monthly, ("Honor", "Crystal", "Coin"))
        self.config.inspect_front("exchange", exchange.visit, options)
