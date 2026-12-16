"""Inspect limited-time monster dungeons without entering an unreviewed fight."""

from dataclasses import dataclass

from sw_core import scout_ui as ui
from sw_core.contracts import Takeover
from sw_core.scout_ticket import Inspection, count, daily_cost, idle


@dataclass(frozen=True)
class Options:
    target: str = "Unset"
    quote_only: bool = True
    energy_budget: int = 0
    battles: int = 0
    fragments: int = 0


def reached(options, attempts, fragments):
    """Attempts include defeats. Fragment cutoffs use observed ownership."""
    count(options.battles)
    count(options.fragments)
    return bool(
        (options.battles and count(attempts) >= options.battles)
        or (options.fragments and count(fragments) >= options.fragments)
    )


def _limit(ctx, options):
    if options.quote_only:
        return None
    if not (options.battles or options.fragments):
        return "no_limit"
    if daily_cost(ctx) >= options.energy_budget:
        return "budget"
    progress = ctx.receipt("progress_" + options.target)
    if progress:
        if not progress.due or progress.status != "verified":
            raise Takeover("UnverifiedSpecialProgress")
        if progress.observed_at <= ctx.instant().timestamp() < progress.due and reached(
            options, progress.values.get("attempts"), progress.values.get("fragments")
        ):
            return "goal"
    return None


def _inspect(ctx, options, before):
    p = ctx.panel
    ticket = Inspection.open(ctx, options, before)
    p.act("browse", lambda v: ticket.check(ctx, options) and ui.centered(v, "area"))
    status = ui.find(p, options.target)
    if status == "selected":
        view = p.view("empty", "list")
        if not ui.selected(view, ui.row_for(view, options.target)):
            raise Takeover("UnconfirmedSpecialTarget")
        if view.kind == "empty":
            ui.centered(view, "closed")
            status = "closed"
        else:
            # A visible row does not prove an open window, a monster's
            # identity, a ticket price or a readable settlement.
            status = "uncalibrated"
    ui.back(p)
    after = p.device.farm_port.read()
    if after.kind != "panel":
        raise Takeover("UnconfirmedSpecialReturn")
    ui.close_repeat(ctx, after)
    due = ui.recheck(ctx)
    ticket.receipt(ctx, options, before, after, status, due)
    return due


def visit(ctx, options: Options):
    idle(ctx, "special", options)
    count(options.battles)
    count(options.fragments)
    if options.target == "Unset":
        return ui.recheck(ctx)
    status = _limit(ctx, options)
    if not status:
        return _inspect(ctx, options, ui.open_repeat(ctx))
    due = ctx.midnight if status == "budget" else ui.recheck(ctx)
    ctx.note(options.target, status, due)
    return due
