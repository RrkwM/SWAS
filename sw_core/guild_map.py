"""Bounded map panning for the reward routes. No actions outside the active workflow."""

from sw_core.contracts import Takeover


def center(box):
    x, y, width, height = box
    return x + width // 2, y + height // 2


def unique(view, key):
    boxes = view.boxes(key)
    if len(boxes) != 1:
        raise Takeover("AmbiguousControl")
    return boxes[0]


def centered(view, key):
    """Bind each observed label to its own center-relative control on the same frame."""
    bounds = view.spec.catalog.get("control_centers", {}).get(key)
    if not bounds:
        raise Takeover("MissingControlBounds")
    dx, y, radius = bounds
    box = unique(view, key)
    x, top = center(box)
    if abs(x - view.width // 2 - dx) > radius or abs(top - y) > radius:
        raise Takeover("MisplacedControl")
    return box


def _move(panel, direction, label, arrived):
    x, y, w, h = label
    x0, y0 = center(label)

    def check(view):
        if arrived(view):
            return False
        nearby = [
            b
            for b in view.boxes("map_labels")
            if abs(center(b)[0] - x0) < w // 2 + 16 and abs(center(b)[1] - y0) < h // 2 + 10
        ]
        return len(nearby) == 1 and max(abs(a - b) for a, b in zip(nearby[0], label, strict=True)) < 15

    panel.act(direction, check, restrict=(x - 16, y - 12, w + 32, h + 24))


def locate(panel, directions, arrived):
    """Inspect both sides of the map. Stop at a repeated viewport or a missing anchor."""
    panel.go("map")
    for direction in directions:
        seen = set()
        for _ in range(panel.catalog["max_pan"] + 1):
            view = panel.view("world")
            if arrived(view):
                return True
            labels = [
                b
                for b in view.boxes("map_labels")
                if 200 <= center(b)[0] < view.width - 200 and 64 < center(b)[1] < 605
            ]
            signature = tuple(sorted((center(b)[0] // 14, center(b)[1] // 14) for b in labels))
            if not labels or signature in seen or len(seen) >= panel.catalog["max_pan"]:
                break
            seen.add(signature)
            _move(panel, direction, min(labels, key=lambda b: abs(center(b)[0] - view.width // 2)), arrived)
    return False
