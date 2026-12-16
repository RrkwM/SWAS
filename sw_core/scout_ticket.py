"""Single-visit evidence for the exclusive lane, including a verified zero-debit return."""

from dataclasses import dataclass

from sw_core.contracts import Screen, Takeover, verify_energy
from sw_core.state import Totals


def count(value):
    if type(value) is not int or value < 0:
        raise Takeover("InvalidExclusiveCount")
    return value


def idle(ctx, mode, options):
    ctx.check()
    ctx.ledger.require_reconciled()
    if (
        ctx.task != ctx.panel.catalog["task"]
        or ctx.panel.catalog["mode"] != mode
        or ctx.task in ctx.ledger.foreground
    ):
        raise Takeover("InvalidExclusiveOwner")
    if ctx.ledger.batch:
        batch = ctx.ledger.batch
        if batch.mode != mode or batch.task != ctx.task:
            raise Takeover("BusyLane")
        # Neither activity has a calibrated running/result screen. Preserve
        # the original ticket, capture evidence, never dismiss or restart.
        ctx.panel.device.runtime.observation()
        raise Takeover("UnconfirmedExclusiveTicket")
    if (
        type(options.quote_only) is not bool
        or not isinstance(options.target, str)
        or (options.target != "Unset" and options.target not in ctx.panel.catalog["targets"])
    ):
        raise Takeover("InvalidExclusivePlan")
    count(options.energy_budget)
    count(ctx.policy.reserve)
    spec = ctx.panel.spec
    for key in spec.catalog["required_ocr"]:
        evidence = spec.ocr.get(spec.signals.get(key))
        if not evidence or not evidence.calibrated:
            raise Takeover("UncalibratedExclusiveControl")


def daily_cost(ctx):
    return ctx.ledger.totals.get(ctx.task, Totals()).energy if ctx.ledger.day == ctx.day else 0


def assess(ctx, options, energy, cost):
    """An observation can be recorded even if the price would be refused."""
    ctx.check()
    if ctx.ledger.batch or not count(cost):
        raise Takeover("InvalidExclusiveQuote")
    allowed = cost <= ctx.available(count(energy)) and daily_cost(ctx) + cost <= count(options.energy_budget)
    if options.quote_only:
        return "quoted", allowed
    if not allowed:
        return "budget", False
    # No real transaction path is available. Changing a calibration flag
    # alone can never create permission to launch or fabricate a receipt.
    evidence = ctx.panel.catalog["calibration"]
    if any(evidence[k]["calibrated"] is not True for k in ("launch", "receipt", "settlement")):
        return "uncalibrated", True
    raise Takeover("MissingExclusiveReceiptRoute")


@dataclass(frozen=True)
class Inspection:
    """Transient inspection authority. It grants no irreversible input and cannot survive a restart."""

    owner: str
    task: str
    day: str
    revision: int
    target: str
    energy: int
    capacity: int
    luck: int | None
    hours: int
    quote_only: bool
    override_luck: bool
    energy_budget: int
    cutoffs: tuple[int, int] | None

    @classmethod
    def open(cls, ctx, options, repeat: Screen):
        mode = ctx.panel.catalog["mode"]
        idle(ctx, mode, options)
        if repeat.kind != "panel" or options.target == "Unset":
            raise Takeover("UnownedBattle")
        repeat.require(pool="normal")
        scout = mode == "scout"
        if scout and (
            type(options.hours) is not int
            or options.hours not in ctx.panel.catalog["hours"]
            or type(options.override_luck) is not bool
        ):
            raise Takeover("InvalidScoutPlan")
        return cls(
            ctx.store.profile,
            ctx.task,
            ctx.day,
            ctx.ledger.revision,
            options.target,
            repeat.number("energy"),
            repeat.number("capacity", 1),
            repeat.number("luck") if scout else None,
            options.hours if scout else 0,
            options.quote_only,
            options.override_luck if scout else False,
            options.energy_budget,
            None if scout else (count(options.battles), count(options.fragments)),
        )

    def check(self, ctx, options):
        idle(ctx, ctx.panel.catalog["mode"], options)
        if (
            self.owner != ctx.store.profile
            or self.task != ctx.task
            or self.day != ctx.day
            or self.revision != ctx.ledger.revision
            or self.target != options.target
            or self.quote_only is not options.quote_only
            or self.energy_budget != options.energy_budget
            or (self.cutoffs and self.cutoffs != (count(options.battles), count(options.fragments)))
            or (
                self.hours
                and (self.hours != options.hours or self.override_luck is not options.override_luck)
            )
            or (self.luck and options.override_luck is not True)
        ):
            raise Takeover("StaleInspection")
        return True

    def balance(self, screen: Screen):
        if screen.kind != "panel":
            raise Takeover("UnverifiedExclusiveReturn")
        screen.require(pool="normal", capacity=self.capacity)
        return verify_energy(self.energy, self.capacity, 0, screen.number("energy"))

    def receipt(self, ctx, options, before, after, status, due, *, offer=None):
        """Verify the round trip before persisting any observation or budget decision."""
        self.check(ctx, options)
        initial, final = self.balance(before), self.balance(after)
        if final < initial:
            raise Takeover("UnverifiedEnergy")
        values = dict(energy=initial, capacity=self.capacity)
        if self.hours:
            values.update(luck=self.luck, hours=self.hours)
        if offer is not None:
            if (
                not self.hours
                or not count(offer.runs)
                or offer.selected is not True
                or count(offer.hours) != self.hours
            ):
                raise Takeover("UnconfirmedScoutQuote")
            status, affordable = assess(ctx, options, initial, offer.price)
            values.update(cost=offer.price, runs=offer.runs, affordable=int(affordable))
        elif status not in {
            "closed",
            "uncalibrated",
            "not_visible",
            "discontinuous",
            "incomplete",
            "unreadable",
        }:
            raise Takeover("UnverifiedExclusiveReturn")
        ctx.note(self.target, status, due, **values)
