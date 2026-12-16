"""Opt-in masked Phase 4 replay. No controller discovery or copies of player frames."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
import pytest

from sw_core import scout, special
from sw_core.contracts import Policy, Takeover
from sw_core.foreground import ExclusiveVisit, Panel
from sw_core.state import StateStore

NOW = datetime(2026, 12, 16, 11, tzinfo=timezone.utc)
SAFE = Policy(20, False, False, 0, False, False, False)


class Pack:
    def __init__(self, root):
        self.root = Path(root)
        self.seen = set()

    def image(self, name, width):
        self.seen.add(name)
        return _image(self.root, name, width)


def _image(root, name, width):
    raw = cv2.imdecode(np.frombuffer((root / (name + ".png")).read_bytes(), np.uint8), 1)
    assert raw.shape == (720, 1280, 3)
    if width == 1280:
        return raw
    # Only synthetic geometry shifts. Preserve the real control pixels.
    left = width - 1280 if name.endswith(("/gate", "/exit")) else (width - 1280) // 2
    board = np.zeros((720, width, 3), np.uint8)
    board[:, left : left + 1280] = raw
    return board


@contextmanager
def _sequence(device, *frames):
    driver = device.driver
    old = driver.click, driver.swipe
    events = []

    def display(frame):
        driver.frames.clear()
        driver.frames.append(frame)

    def advance(*event):
        events.append(event)
        if len(events) >= len(frames):
            return False
        display(frames[len(events)])
        return True

    display(frames[0])
    driver.click = driver.swipe = advance
    try:
        yield events
        assert len(events) == len(frames) - 1
    finally:
        driver.click, driver.swipe = old


def _context(device, tmp, domain):
    task = "ScoutBattle" if domain == "scout" else "FarmSpecialMonster"
    return ExclusiveVisit(device, domain, task, StateStore(tmp, task), SAFE, NOW)


def _run(device, root, width, domain, options, names):
    frames = [root.image(name, width) for name in names.split()]
    with TemporaryDirectory() as tmp, _sequence(device, *frames) as events:
        ctx = _context(device, Path(tmp), domain)
        due = (scout if domain == "scout" else special).visit(ctx, options)
        ctx.panel.clean()
        receipt = ctx.receipt(options.target)
        assert receipt and NOW < due <= ctx.midnight and receipt.due == int(due.timestamp())
        assert not ctx.ledger.batch and not ctx.ledger.pending and ctx.ledger.last_luck is None
        assert ctx.ledger == ctx.store.read() and not ctx.ledger.totals
        return receipt, events


def _after_reset(device, root, width):
    names = "scout/gate scout/positive scout/exit"
    receipt, taps = _run(device, root, width, "scout", scout.Options("Giant"), names)
    assert receipt.status == "waiting_luck" and receipt.values == {"luck": 500}
    assert len(taps) == 2
    names = (
        "scout/gate scout/positive scout/gate scout/openAfterReset "
        "scout/priceAfterReset scout/backAfterReset scout/exit"
    )
    options = scout.Options("Giant", override_luck=True)
    receipt, taps = _run(device, root, width, "scout", options, names)
    assert receipt.status == "quoted" and len(taps) == 6
    assert receipt.values == dict(
        luck=500, energy=3242, capacity=500, hours=2, cost=125, runs=47, affordable=0
    )


def _scout_route(device, root, width):
    for hours, price, runs, left in ((2, 125, 47, 555), (4, 250, 95, 747), (8, 500, 190, 937)):
        intro = "scout/duration4" if hours == 2 else "scout/cairos"
        names = f"scout/gate special/main scout/gate scout/intro {intro} scout/duration{hours} scout/decline scout/exit"
        receipt, taps = _run(device, root, width, "scout", scout.Options("Giant", hours), names)
        assert receipt.status == "quoted" and receipt.values == dict(
            luck=0, energy=3364, capacity=500, hours=hours, cost=price, runs=runs, affordable=0
        )
        dx, edge = (width - 1280) // 2, width - 1280
        for (x, y), (a, b, w, h) in zip(
            taps,
            (
                (548 + edge, 641, 92, 59),
                (1171 + dx, 77, 48, 50),
                (666 + edge, 639, 107, 63),
                (976 + dx, 211, 216, 44),
                (left + dx, 437, 171, 117),
                (1139 + dx, 53, 26, 28),
                (1171 + dx, 77, 48, 50),
            ),
            strict=True,
        ):
            assert a <= x < a + w and b <= y < b + h
    names = (
        "scout/gate special/main scout/gate scout/intro scout/cairos "
        "scout/scroll scout/steel scout/decline scout/exit"
    )
    receipt, taps = _run(device, root, width, "scout", scout.Options("Steel", 2, False, False, 200), names)
    assert receipt.status == "uncalibrated" and receipt.values["cost"] == 113 and receipt.values["runs"] == 45
    assert len(taps[4]) == 5 and taps[4][0] == taps[4][2] and taps[4][1] > taps[4][3]
    x, y = taps[5]
    assert 294 <= x - dx < 469 and 322 <= y < 392


def _special_route(device, root, width):
    names = "special/gate special/main special/floors special/cairo0 special/secret special/back special/gate"
    receipt, taps = _run(device, root, width, "special", special.Options("Secret"), names)
    assert receipt.status == "closed"
    dx = (width - 1280) // 2
    x, y, end, bottom, _ = taps[2]
    assert 285 < x - dx < 475 and end == x and 200 < bottom < y < 660
    x, y = taps[3]
    assert 295 <= x - dx < 473 and 526 <= y < 603
    panel = Panel(device, "special", lambda: None)
    for name in ("secret", "secretsafe", "mapSD"):
        with _sequence(device, root.image("special/" + name, width)):
            assert panel.view("empty").has("closed")
    names = (
        "special/gate special/main special/floors special/cairo0 special/rev1 "
        "special/cairo1 special/cairo2 special/cairo3 special/back special/gate"
    )
    for target in ("Hero", "Event"):
        receipt, taps = _run(device, root, width, "special", special.Options(target), names)
        assert receipt.status == "not_visible" and all(len(s) == 5 for s in taps[2:-2])


def _contradictions(device, root, width):
    p = Panel(device, "scout", lambda: None)
    dx = (width - 1280) // 2
    for name in ("raid", "other"):
        with _sequence(device, root.image("scout/" + name, width)):
            frame = device.runtime.observation()
            assert not frame.match([p.spec.scenes["list"]])[1]
    frame = root.image("scout/duration2", width)
    with _sequence(device, frame), pytest.raises(Takeover, match="WrongScoutTarget"):
        scout.quote(p.view("list"), "Steel")
    with _sequence(device, frame, frame) as events, pytest.raises(Takeover, match="UnconfirmedScoutQuote"):
        scout._choose(p, scout.Options("Giant", 4))
    assert len(events) == 1
    wrong_digit = root.image("scout/duration4", width)
    eight = root.image("scout/duration8", width)
    wrong_digit[454:485, dx + 758 : dx + 783] = eight[454:485, dx + 948 : dx + 973]
    with _sequence(device, wrong_digit), pytest.raises(Takeover):
        scout.quote(p.view("list"), "Giant")
    duplicate = frame.copy()
    duplicate[426:455, dx + 742 : dx + 799] = frame[426:455, dx + 552 : dx + 609]
    with _sequence(device, duplicate), pytest.raises(Takeover, match="AmbiguousControl"):
        scout.quote(p.view("list"), "Giant")
    for left, top, w, h in ((548, 423, 63, 35), (641, 454, 24, 34), (600, 500, 90, 40)):
        masked = frame.copy()
        masked[top : top + h, left + dx : left + dx + w] = 0
        with _sequence(device, masked), pytest.raises(Takeover):
            scout.quote(p.view("list"), "Giant")


def read_luck(device, root, live):
    """The two separately approved repeat-panel captures, with no other album reads."""
    for width in (1280, 1680):
        for key, expected in (("1/panel", 44), ("2/panel", 0)):
            with _sequence(device, _image(Path(root), key, width)):
                device.farm_port.reset_visit()
                frame = device.farm_port.read()
                assert frame.kind == "panel"
                frame.require(pool="normal", luck=expected)

        frames = (
            _image(live, "scout/gate", width),
            _image(root, "1/panel", width),
            _image(live, "scout/exit", width),
        )
        with TemporaryDirectory() as tmp, _sequence(device, *frames) as events:
            ctx = _context(device, Path(tmp), "scout")
            due = scout.visit(ctx, scout.Options("Giant"))
            ctx.panel.clean()
            receipt = ctx.receipt("Giant")
            assert receipt.status == "waiting_luck" and receipt.values == {"luck": 44}
            assert len(events) == 2 and NOW < due <= ctx.midnight
            assert not ctx.ledger.batch and not ctx.ledger.pending


def replay(device, root):
    root = Pack(root)
    for width in (1280, 1680):
        _after_reset(device, root, width)
        _scout_route(device, root, width)
        # A real client can retain the entire quote after the first close.
        frames = (
            "scout/gate special/main scout/gate scout/intro scout/cairos "
            "scout/duration4 scout/duration4 scout/decline scout/exit"
        )
        receipt, taps = _run(device, root, width, "scout", scout.Options("Giant", 4), frames)
        assert receipt.status == "quoted" and len(taps) == 8
        assert taps[-3] == taps[-2] and taps[-1] != taps[-2]
        _special_route(device, root, width)
        _contradictions(device, root, width)
    return len(root.seen)
