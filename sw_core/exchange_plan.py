"""Player-defined priorities and common safeguards for calendar-limited orders."""

from dataclasses import dataclass, field
from datetime import timedelta

from sw_core.contracts import Takeover
from sw_core.cycles import calendar_window


@dataclass(frozen=True)
class Options:
    order: tuple[str, ...] = ()
    limits: dict[str, int] = field(default_factory=dict)
    spend: bool = False
    budgets: dict[str, int] = field(default_factory=dict)


def receivable(panel, item):
    """A verified quote does not establish what happens after a debit."""
    receipt = panel.catalog.get("extras", {}).get("receipt_dialog", {})
    return (
        receipt.get("calibrated") is True
        and panel.catalog["items"][item].get("calibrated") is True
        and all(field.calibrated for field in panel.spec.reads.values())
    )


def plan(ctx, options):
    """Follow the player's order and deduct previously settled units from each positive limit."""
    period = ctx.panel.catalog["schedules"].get(ctx.task)
    catalog = ctx.panel.catalog["items"]
    permitted = {k: v for k, v in catalog.items() if v["period"] == period}
    if (
        period not in ("weekly", "monthly")
        or type(options.spend) is not bool
        or not isinstance(options.order, tuple)
        or not all(isinstance(item, str) for item in options.order)
        or not isinstance(options.limits, dict)
        or not isinstance(options.budgets, dict)
        or len(set(options.order)) != len(options.order)
        or set(options.order) - permitted.keys()
        or options.limits.keys() - set(options.order)
        or options.budgets.keys() - {entry["currency"] for entry in permitted.values()}
        or any(type(v) is not int or v < 0 for v in (*options.limits.values(), *options.budgets.values()))
    ):
        raise Takeover("InvalidPriority")
    ctx.check()
    window = calendar_window(ctx.instant(), period)
    cycle = ctx.ledger.cycles.get(ctx.task)
    if (
        cycle
        and cycle.end > window.start
        and (cycle.start != window.start or cycle.end != int(window.due.timestamp()))
    ):
        raise Takeover("ConflictingPeriod")
    selected = {}
    for item in options.order:
        authorized = options.limits.get(item, 0)
        spent = cycle.counts.get(item, 0) if cycle and cycle.start == window.start else 0
        if authorized > spent and permitted[item].get("calibrated") is True:
            selected[item] = authorized - spent
    if selected and options.spend and any(not field.calibrated for field in ctx.panel.spec.reads.values()):
        raise Takeover("UncalibratedOrder")
    return window, selected


def recheck(ctx, window, key, status):
    """Retry a missed observation, never a purchase or a disputed confirmation."""
    ctx.ledger.require_reconciled()
    minutes = ctx.panel.catalog["recheck_minutes"]
    if type(minutes) is not int or minutes <= 0 or status not in {"unseen", "unverified"}:
        raise Takeover("InvalidRecheck")
    due = min(window.due, ctx.instant() + timedelta(minutes=minutes))
    ctx.note(key, status, due)
    return due


def center(box):
    x, y, w, h = box
    return x + w // 2, y + h // 2


def one(view, signal):
    boxes = view.boxes(signal)
    return boxes[0] if len(boxes) == 1 else None


def number(value):
    return int(value.replace(",", ""))


def close_home(panel):
    panel.wait("settle")
    panel.view("island")
