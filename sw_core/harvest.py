"""Harvest only unambiguous markers in the visible cluster around the temple."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core.contracts import Fault, Takeover
from sw_core.foreground import Visit


@dataclass(frozen=True)
class Options:
    extractor_hours: int = 0
    fountain_hours: int = 0
    ancient_hours: int = 0
    forest_hours: int = 0
    mine_hours: int = 0
    giant_hours: int = 0
    dragon_hours: int = 0
    extractor_offset: str = ""
    fountain_offset: str = ""
    ancient_offset: str = ""
    forest_offset: str = ""
    mine_offset: str = ""
    giant_offset: str = ""
    dragon_offset: str = ""


@dataclass
class Slot:
    key: str
    hours: int
    point: tuple[int, int] | None
    automatic: bool
    due: datetime | None


def _center(box):
    x, y, w, h = box
    return x + w // 2, y + h // 2


def _offset(box, anchor):
    x, y = _center(box)
    u, v = _center(anchor)
    return x - u, y - v


def _within(point, radius):
    return all(abs(n) <= limit for n, limit in zip(point, radius, strict=True))


def _near(a, b, tolerance):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= tolerance


def _parse(value, radius):
    if not isinstance(value, str):
        raise Takeover("InvalidOffset")
    if not value.strip():
        return None
    try:
        dx, dy = (int(n) for n in value.split(","))
    except ValueError as exc:
        raise Takeover("InvalidOffset") from exc
    if not _within((dx, dy), radius):
        raise Takeover("OutsideCluster")
    return dx, dy


def _slots(ctx, options, kind, names):
    hours = [getattr(options, f"{key}_hours") for key in names]
    if any(type(n) is not int or not 0 <= n <= 24 for n in hours):
        raise Takeover("InvalidHarvestPeriod")
    radius = ctx.panel.catalog["radius"]
    points = [_parse(getattr(options, f"{key}_offset"), radius) for key in names]
    automatic = len(set(hours)) == 1 and not any(points)
    slots = []
    for i, (name, interval, point) in enumerate(zip(names, hours, points, strict=True)):
        if not interval:
            continue
        # Identical icons have no printed building name. Auto slots identify positions only.
        key = f"{kind}_{i + 1}" if automatic and len(names) > 1 else name
        previous = ctx.receipt(key)
        due = None
        if previous:
            if previous.due > ctx.now.timestamp():
                due = datetime.fromtimestamp(previous.due, ctx.now.tzinfo)
            values = previous.values
            if automatic and {"x", "y"} <= values.keys():
                point = values["x"] - radius[0], values["y"] - radius[1]
                if not _within(point, radius):
                    raise Takeover("InvalidClusterHistory")
        slots.append(Slot(key, interval, point, automatic, due))
    return slots


def _anchor(view):
    found = view.boxes("temple")
    return found[0] if len(found) == 1 else None


def _markers(view, kind, anchor, radius):
    return [(_offset(box, anchor), box) for box in view.boxes(kind) if _within(_offset(box, anchor), radius)]


def _bind(slots, markers, tolerance):
    """Reserve old locations first, including any still cooling down or currently absent."""
    fixed = [s.point for s in slots if s.point]
    available = [s for s in slots if s.automatic and not s.point]
    unseen = sorted(p for p, _ in markers if all(not _near(p, q, tolerance) for q in fixed))
    if len(unseen) <= len(available):
        for slot, point in zip(available, unseen):
            slot.point = point


def _target(slot, slots, markers, tolerance, excluded):
    point = slot.point
    if not point:
        return None
    if any(s is not slot and s.point and _near(point, s.point, 2 * tolerance) for s in slots):
        return None
    if any(_near(point, p, 2 * tolerance) for p in excluded):
        return None
    hits = [box for p, box in markers if _near(point, p, tolerance)]
    return hits[0] if len(hits) == 1 else None


def _nearby(view, box, tolerance):
    return [
        (kind, candidate)
        for kind in view.spec.catalog["groups"]
        for candidate in view.boxes(kind)
        if _near(_center(box), _center(candidate), tolerance)
    ]


def _collect(ctx, slot, kind, anchor, box, tolerance):
    def unchanged(fresh):
        return _anchor(fresh) == anchor and _nearby(fresh, box, tolerance) == [(kind, box)]

    def verify():
        after = ctx.panel.view("island")
        if _anchor(after) != anchor or _nearby(after, box, tolerance):
            raise Takeover("HarvestNotVerified")
        return after

    ctx.begin(slot.key)
    try:
        ctx.panel.act(kind, unchanged, restrict=box)
        verify()
        # An animated marker may briefly disappear without a successful collection.
        ctx.panel.wait("settle")
        return verify()
    except Takeover:
        raise
    except Fault as exc:
        raise Takeover("HarvestInterrupted") from exc


def visit(ctx: Visit, options: Options) -> datetime:
    catalog = ctx.panel.catalog
    radius = catalog["radius"]
    tolerance = catalog["tolerance"]
    plan = {k: _slots(ctx, options, k, names) for k, names in catalog["groups"].items()}
    excluded = [
        point
        for names in catalog["groups"].values()
        for name in names
        if not getattr(options, f"{name}_hours")
        and (point := _parse(getattr(options, f"{name}_offset"), radius))
    ]
    view = None
    if any(not s.due and (s.point or s.automatic) for group in plan.values() for s in group):
        ctx.panel.go("home")
        view = ctx.panel.view("island")
    anchor = _anchor(view) if view else None
    deadlines = []
    for kind, slots in plan.items():
        if not slots:
            continue
        if anchor:
            _bind(slots, _markers(view, kind, anchor, radius), tolerance)
        for slot in slots:
            if slot.due:
                deadlines.append(slot.due)
                continue
            markers = _markers(view, kind, anchor, radius) if anchor else []
            box = _target(slot, slots, markers, tolerance, excluded)
            if box and _nearby(view, box, tolerance) != [(kind, box)]:
                box = None
            if box:
                view = _collect(ctx, slot, kind, anchor, box, tolerance)
                status = "collected"
            elif not slot.point and not slot.automatic:
                status = "unbound"
            else:
                status = "unseen" if anchor else "no_anchor"
            due = ctx.instant() + timedelta(hours=slot.hours)
            evidence = {}
            if slot.point:
                evidence = dict(x=slot.point[0] + radius[0], y=slot.point[1] + radius[1])
            if box:
                ctx.finish(
                    may_credit_energy=kind == "energy", receipts=ctx.record(slot.key, status, due, **evidence)
                )
            else:
                ctx.note(slot.key, status, due, **evidence)
            deadlines.append(due)
    return min(deadlines, default=ctx.midnight)
