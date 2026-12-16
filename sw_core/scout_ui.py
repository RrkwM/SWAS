"""Shared repeat-panel inspection and bounded, identity-preserving Cairos list movement."""

from dataclasses import dataclass
from datetime import timedelta

from sw_core.contracts import Takeover
from sw_core.vision import Reader


def recheck(ctx):
    return min(ctx.midnight, ctx.instant() + timedelta(minutes=ctx.panel.catalog["review_minutes"]))


def one(view, key):
    boxes = view.boxes(key)
    if len(boxes) != 1:
        raise Takeover("AmbiguousControl")
    return boxes[0]


def inside(width, rect, box):
    left, top, w, h = rect
    left += width // 2
    x, y, dx, dy = box
    return left <= x < x + dx <= left + w and top <= y < y + dy <= top + h


def centered(view, key):
    box = one(view, key)
    if not inside(view.width, view.spec.catalog[key], box):
        raise Takeover("MisplacedControl")
    return box


def open_repeat(ctx):
    """Prove the client is idle too. An empty ledger alone is insufficient."""
    ctx.check()
    if ctx.ledger.batch is not None:
        raise Takeover("BusyLane")
    ctx.panel.go("portal")
    device = ctx.panel.device
    port = device.farm_port
    port.reset_visit()
    screen = port.read()
    if screen.kind != "panel":
        raise Takeover("UnownedBattle")
    if screen.fields.get("pool") == "dimension":
        # The previous repeat task may have left the independent pool selected.
        spec = device.manifest.battle
        change = spec.commands["set_normal"]

        def same(frame):
            ctx.check()
            return Reader(spec, frame).read() == screen

        device.runtime.checked(change, same)
        screen = port.read()
        if screen.kind != "panel":
            raise Takeover("UnverifiedPool")
    screen.require(pool="normal")
    screen.number("capacity", 1)
    screen.number("energy")
    return screen


def close_repeat(ctx, screen):
    ctx.check()
    if screen.kind != "panel" or ctx.panel.device.farm_port.act("leave", screen).kind != "idle":
        raise Takeover("UnconfirmedExit")


@dataclass(frozen=True)
class Row:
    label: str
    box: tuple[int, ...]


def rows(view):
    """The display strings are transient, never persisted or logged."""
    if not view.spec.reads["rows"].calibrated:
        raise Takeover("UncalibratedRows")
    entries = sorted((Row(m[0], box) for m, box in view.items("rows")), key=lambda r: r.box[1])
    if len({r.label for r in entries}) != len(entries) or any(
        a.box[1] + a.box[3] >= b.box[1] for a, b in zip(entries, entries[1:])
    ):
        raise Takeover("AmbiguousRows")
    return entries


def row_for(view, target):
    names = view.spec.catalog["titles"]
    return next((r for r in rows(view) if names.get(r.label) == target), None)


def selected(view, row):
    if row is None or not view.has("arrow"):
        return False
    _, top, _, height = row.box
    _, y, _, h = centered(view, "arrow")
    return top <= y + h // 2 < top + height


def _act(panel, command, row):
    # Narrow the native control to one OCR line. An unrelated row can never
    # replace it between observation and the actual swipe or click.
    x, y, w, h = row.box
    if command == "more" and y + h // 2 < 480:
        raise Takeover("UnsafeListMovement")

    def verify(view):
        if row not in rows(view):
            return False
        u, v, dx, dy = one(view, "pick" if command == "pick" else "row")
        return x < u + dx // 2 < x + w and y < v + dy // 2 < y + h

    return panel.act(command, verify, restrict=(x - 12, y - 12, w + 24, h + 24))


def find(panel, target):
    """Distinguish an unseen target from a positively closed or uncalibrated one."""
    previous = ()
    seen = set()
    for _ in range(panel.catalog["max_pages"]):
        view = panel.view("list")
        page = rows(view)
        if not page:
            return "unreadable"
        labels = tuple(r.label for r in page)
        if labels == previous:
            return "not_visible"
        if labels in seen or (
            previous
            and not any(previous[-n:] == labels[:n] for n in range(1, min(len(previous), len(labels)) + 1))
        ):
            return "discontinuous"
        seen.add(labels)
        previous = labels
        row = next((r for r in page if panel.catalog["titles"].get(r.label) == target), None)
        if row:
            if panel.catalog["targets"][target].get("calibrated") is not True:
                return "uncalibrated"
            if not selected(view, row):
                _act(panel, "pick", row)
                view = panel.view("list")
                if not selected(view, row_for(view, target)):
                    raise Takeover("UnconfirmedSelection")
            return "selected"
        _act(panel, "more", page[-1])
    return "incomplete"


def back(panel):
    return panel.act("back", lambda v: centered(v, "detail_x"))
