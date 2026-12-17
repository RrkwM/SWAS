"""Collect visible production markers and schedule from each building's storage clock."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core.contracts import Fault, Takeover, UnknownPage
from sw_core.foreground import Visit


@dataclass(frozen=True)
class Options:
    collect_energy: bool = True
    collect_mana: bool = True
    collect_crystal: bool = True


def _center(box):
    x, y, w, h = box
    return x + w // 2, y + h // 2


def _near(a, b, tolerance):
    x, y = _center(a)
    u, v = _center(b)
    return max(abs(x - u), abs(y - v)) <= tolerance


def _unique(view, key):
    # Two template scales can report the same patch one pixel apart.
    hits = []
    for box in view.boxes(key):
        if not any(_near(box, previous, 2) for previous in hits):
            hits.append(box)
    return hits


def _anchor(view):
    found = _unique(view, "temple")
    return found[0] if len(found) == 1 else None


def _markers(view, kind, anchor):
    x, y = _center(anchor)
    w, h = view.spec.catalog["radius"]
    return [
        box for box in _unique(view, kind) if abs(_center(box)[0] - x) <= w and abs(_center(box)[1] - y) <= h
    ]


def _sources(view, names, markers):
    """Associate clocks only. An inferred position is never a click target."""
    if len(names) == 1:
        return {box: names[0] for box in markers}
    links = view.spec.catalog["marker_alignment"]
    result = {}
    for key in names:
        if key not in links:
            continue
        boxes = _unique(view, key)
        if len(boxes) != 1:
            continue
        x, y = _center(boxes[0])
        dx, dy, tolerance = links[key]
        nearby = [box for box in markers if _near(box, (x + dx, y + dy, 0, 0), tolerance)]
        if len(nearby) == 1:
            result.setdefault(nearby[0], []).append(key)
    return {box: keys[0] for box, keys in result.items() if len(keys) == 1}


def _nearby(view, box):
    return [
        (kind, candidate)
        for kind in view.spec.catalog["groups"]
        for candidate in _unique(view, kind)
        if _near(box, candidate, view.spec.catalog["tolerance"])
    ]


def _collect(ctx, key, kind, anchor, box):
    def unchanged(fresh):
        return _anchor(fresh) == anchor and _nearby(fresh, box) == [(kind, box)]

    def verify():
        after = ctx.panel.view("island")
        if _anchor(after) != anchor or _nearby(after, box):
            raise Takeover("HarvestNotVerified")
        return after

    ctx.begin(key)
    try:
        ctx.panel.act(kind, unchanged, restrict=box)
        verify()
        ctx.panel.wait("settle")
        after = verify()
    except Takeover:
        raise
    except Fault as exc:
        raise Takeover("HarvestInterrupted") from exc
    # The free collection is complete even if reading the building later fails.
    due = ctx.instant() + timedelta(seconds=ctx.panel.catalog["retry_seconds"])
    ctx.finish(may_credit_energy=kind == "energy", receipts=ctx.record(key, "collected", due))
    return after


def _production(view, key):
    fields = view.spec.reads
    identity = next(
        (m.lastgroup for k in view.spec.catalog["identity"] if fields[k].calibrated and (m := view.match(k))),
        None,
    )
    if identity != key or not all(fields[k].calibrated for k in ("rate", "timer")):
        return None
    rate, timer = view.match("rate"), view.match("timer")
    if not rate or not timer:
        return None
    amount = int(rate[1])
    interval = int(rate[2]) * (3600 if rate["hours"] else 60)
    capacity, hours, minutes, seconds = map(int, timer.groups())
    remaining = hours * 3600 + minutes * 60 + seconds
    if not 0 < remaining <= ((capacity + amount - 1) // amount) * interval:
        return None
    return dict(amount=amount, interval=interval, capacity=capacity, remaining=remaining)


def _grass(view):
    for name, area in view.spec.surfaces.items():
        if view.covers(name):
            x, y, w, h = area.regions[0]
            return name, (view.width // 2 + x, y, w, h)
    return None


def _pad(box, width, height, margin):
    x, y, w, h = box
    left = max(0, x - margin)
    top = max(0, y - margin)
    right = min(width, x + w + margin)
    bottom = min(height, y + h + margin)
    return left, top, right - left, bottom - top


def _inspect(ctx, view, key, anchor):
    panel = ctx.panel
    bodies = _unique(view, key)
    if len(bodies) != 1 or not _grass(view):
        return view, None
    box = bodies[0]
    if _nearby(view, box):
        return view, None
    margin = view.spec.catalog["tolerance"] // 2
    region = _pad(box, view.width, getattr(view, "height", 720), margin)

    def unchanged(fresh):
        fresh_anchor = _anchor(fresh)
        fresh_bodies = _unique(fresh, key)
        return (
            fresh_anchor is not None
            and _near(fresh_anchor, anchor, 2)
            and len(fresh_bodies) == 1
            and _near(fresh_bodies[0], box, margin)
            and not _nearby(fresh, fresh_bodies[0])
            and _grass(fresh) is not None
        )

    try:
        panel.act(key, unchanged, restrict=region)
    except UnknownPage:
        return panel.view("island"), None
    panel.act("details")
    info = panel.view("info")
    reading = _production(info, key)
    at = ctx.instant()
    panel.act("accept")
    ground = _grass(panel.view("selected"))
    if not ground:
        raise Takeover("NoSafeGround")
    name, patch = ground
    panel.act("unselect", lambda fresh: fresh.covers(name), restrict=patch)
    island = panel.view("island")
    if reading:
        full = at + timedelta(seconds=reading["remaining"])
        due = max(
            ctx.instant() + timedelta(seconds=panel.catalog["minimum_seconds"]),
            full - timedelta(seconds=panel.catalog["lead_seconds"]),
        )
        ctx.note(key, "tracked", due, full_at=int(full.timestamp()), **reading)
        return island, due
    return island, None


def _cached(ctx, key):
    receipt = ctx.receipt(key)
    if receipt and receipt.status == "tracked" and receipt.due > ctx.instant().timestamp():
        return datetime.fromtimestamp(receipt.due, ctx.now.tzinfo)
    return None


def visit(ctx: Visit, options: Options) -> datetime:
    catalog = ctx.panel.catalog
    switches = dict(energy=options.collect_energy, mana=options.collect_mana, gem=options.collect_crystal)
    if any(type(v) is not bool for v in switches.values()):
        raise Takeover("InvalidHarvestPlan")
    if not any(switches.values()):
        return ctx.midnight

    ctx.panel.go("home")
    view = ctx.panel.view("island")
    anchor = _anchor(view)
    deadlines = []
    retry = not anchor
    for kind, names in catalog["groups"].items():
        if not switches[kind]:
            continue
        markers = _markers(view, kind, anchor) if anchor else []
        collected = set()
        if len(markers) <= len(names):
            sources = _sources(view, names, markers)
            for i, box in enumerate(sorted(markers)):
                if _nearby(view, box) != [(kind, box)]:
                    retry = True
                    continue
                key = sources.get(box, f"{kind}_{i + 1}")
                view = _collect(ctx, key, kind, anchor, box)
                collected.add(key)
        else:
            retry = True

        refreshed = set()
        for key in names:
            cached = _cached(ctx, key)
            if cached and not collected:
                deadlines.append(cached)
                continue
            if not anchor or key not in catalog["bodies"] or not _unique(view, key):
                if cached:
                    deadlines.append(cached)
                elif ctx.receipt(key):
                    # A previously tracked building can temporarily be off screen.
                    retry = True
                continue
            view, due = _inspect(ctx, view, key, anchor)
            anchor = _anchor(view)
            if due:
                deadlines.append(due)
                refreshed.add(key)
            else:
                retry = True
                if cached:
                    deadlines.append(cached)
        # Resource icons can be shared. Seeing one timer does not prove that it
        # belongs to the one building just collected. Keep the earlier check.
        if collected - refreshed and len(refreshed) < len(names):
            retry = True
    now = ctx.instant()
    if retry or not deadlines:
        deadlines.append(now + timedelta(seconds=catalog["retry_seconds"]))
    return max(now + timedelta(seconds=catalog["minimum_seconds"]), min(deadlines))
