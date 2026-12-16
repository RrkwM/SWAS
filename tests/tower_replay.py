"""Opt-in Phase 4 masked frames. 1680-wide fixtures are a layout regression, not field evidence."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
import pytest

from sw_core import guild, tower, tower_screen
from sw_core.contracts import Takeover, UnknownPage
from sw_core.cycles import calendar_window
from sw_core.foreground import View, Visit
from sw_core.state import Ledger, StateStore
from tests.front_replay import DEFAULT
from tests.memory import MemoryController, active_ticket, scene

NOW = datetime(2026, 12, 16, 17, tzinfo=timezone(timedelta(hours=8)))


def _shift(frame, domain, key, width):
    if width == 1280:
        return frame
    half = (width - 1280) // 2
    shifted = np.pad(frame, ((0, 0), (half, half), (0, 0)))

    def move(x, y, w, h, side):
        shifted[y : y + h, x + half : x + half + w] = 0
        left = x + side * 2 * half
        shifted[y : y + h, left : left + w] = frame[y : y + h, x : x + w]

    if key in {
        "world",
        "map2",
        "landing",
        "newworld",
        "full",
        "center",
        "dismiss",
        "east",
        "returning",
        "final",
    } or (domain == "tower" and key == "exit"):
        move(1140, 0, 140, 48, 1)
        move(1150, 612, 130, 108, 1)
    elif domain == "tower":
        if key in {"normalprep", "hardprep"}:
            move(1150, 0, 130, 68, 1)
            move(971, 429, 309, 291, 1)
        elif key in {"manual", "toggle", "auto"}:
            move(0, 590, 299, 130, 0)
            move(1020, 0, 260, 251, 1)
        elif key in {"stop", "done"}:
            move(0, 580, 290, 94, 0)
        elif key in {
            "normal",
            "hard",
            "hardagain",
            "normalagain",
            "menu",
            "hardmenu",
            "ready12",
            "ready21",
            "switch",
            "restored",
        }:
            move(150, 0, 271, 53, 0)
    elif key in {"rival", "fight", "exit", "begins", "closed"}:
        move(1030, 0, 250, 53, 1)
        move(636, 600, 644, 120, 1)
    elif key in {"select", "switch", "inactive"}:
        move(1150, 612, 130, 108, 1)
    return shifted


class Replay:
    def __init__(self, device, root, tmp, width):
        assert isinstance(device.driver, MemoryController)
        self.device = device
        self.root = Path(root)
        self.tmp = Path(tmp)
        self.width = width
        self.domain = "tower"
        self.seen = set()

    def image(self, key):
        if not isinstance(key, str):
            return key
        self.seen.add((self.domain, key))
        data = (self.root / self.domain / (key + ".png")).read_bytes()
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        assert frame.shape == (720, 1280, 3)
        return _shift(frame, self.domain, key, self.width)

    @contextmanager
    def steps(self, *keys):
        """Only replace passive frames on the simulated controller. Maa still owns every transition."""
        driver = self.device.driver
        old = driver.click, driver.swipe
        events = []

        def present(step):
            driver.frames.clear()
            driver.frames.extend(self.image(k) for k in (step if isinstance(step, tuple) else (step,)))

        def respond(*args):
            events.append(args)
            if len(events) >= len(keys):
                return False
            present(keys[len(events)])
            return True

        present(keys[0])
        driver.click = driver.swipe = respond
        try:
            yield events
            assert len(events) == len(keys) - 1
        finally:
            driver.click, driver.swipe = old

    def context(self, task, label, *, online=False):
        self.domain = "tower" if task == "ToA" else "guild"
        store = StateStore(self.tmp, f"{task}{label}{self.width}")
        if online:
            store.save(Ledger(0, active_ticket(NOW), None, 0))
        return Visit(self.device, self.domain, task, store, DEFAULT, NOW)

    def view(self, key):
        with self.steps(key):
            frame = self.device.runtime.observation()
            return View(self.device.manifest.activities[self.domain], frame, "")


def _hits(events, expected, width):
    assert len(events) == len(expected)
    for actual, (x, y, side) in zip(events, expected, strict=True):
        extra = width - 1280
        delta = {"center": extra // 2, "left": 0, "right": extra}[side]
        assert abs(actual[0] - x - delta) <= 18 and abs(actual[1] - y) <= 15


def _tower(r):
    ctx = r.context("ToA", "normal", online=True)
    with r.steps(
        "world",
        "choose",
        "normal",
        "normalprep",
        "manual",
        ("toggle", "single"),
        "chest",
        "drop",
        "stop",
        "ready12",
        "exit",
    ) as taps:
        due = tower.visit(ctx, tower.Options(20, strategy="adaptive"))
        assert NOW < due < NOW + timedelta(minutes=1)
        ctx.panel.clean()
    _hits(
        taps,
        [
            (376, 654, "center"),
            (437, 388, "center"),
            (638, 621, "center"),
            (1112, 529, "right"),
            (234, 675, "left"),
            (640, 257, "center"),
            (628, 418, "center"),
            (640, 598, "center"),
            (872, 389, "center"),
            (1121, 73, "center"),
        ],
        r.width,
    )
    assert ctx.ledger.pending is None and ctx.ledger.tower["normal"].floor == 11
    assert ctx.ledger.front_spent == 3 and ctx.ledger.batch.ticket == "ticket"
    assert ctx.receipt("normal").values["cost"] == 3
    assert tower_screen.cleared(r.view("ready12")) == [11]

    # Reuse the observed board after a simulated cancel. All ordinary energy is reserved.
    ctx = r.context("ToA", "reserve", online=True)
    available, _ = tower_screen.meter(r.view("normal"))
    ctx.save(foreground={"WorldBoss": available})
    with r.steps("world", "choose", "normal", "normalprep", "normal", "exit") as taps:
        due = tower.visit(ctx, tower.Options(20, order=("normal",), strategy="adaptive"))
        assert due == NOW + timedelta(minutes=ctx.panel.catalog["recheck_minutes"])
        ctx.panel.clean()
    _hits(taps[-2:], [(1243, 27, "right"), (1121, 73, "center")], r.width)
    assert not ctx.ledger.pending and not ctx.ledger.tower and not ctx.ledger.front_spent

    ctx = r.context("ToA", "hard")
    progress = (
        "auto",
        "seq12",
        "seq37",
        "seq69",
        "seq103",
        "seq137",
        "seq163",
        "seq194",
        "seq230",
        "seq265",
        "finish",
    )
    with r.steps(
        "world",
        "choose",
        "normal",
        "menu",
        "hardagain",
        "hardprep",
        progress,
        "gold",
        "multi",
        "done",
        "ready21",
        "exit",
    ) as taps:
        due = tower.visit(ctx, tower.Options(0, 20, order=("hard",), strategy="adaptive"))
        assert due == calendar_window(NOW, "tower").due
        ctx.panel.clean()
    _hits(
        taps,
        [
            (376, 654, "center"),
            (437, 388, "center"),
            (225, 647, "center"),
            (429, 521, "center"),
            (638, 621, "center"),
            (1115, 618, "right"),
            (640, 257, "center"),
            (628, 418, "center"),
            (639, 577, "center"),
            (872, 389, "center"),
            (1121, 73, "center"),
        ],
        r.width,
    )
    assert ctx.ledger.pending is None and ctx.ledger.tower["hard"].floor == 20
    assert ctx.receipt("hard").values["count"] == 10 and ctx.receipt("hard").values["cost"] == 30

    ctx = r.context("ToA", "restore")
    with r.steps("ready21", "switch", "restored") as taps:
        ready = tower_screen.select(ctx.panel, "normal")
        assert ready.floor == 12
    _hits(taps, [(225, 647, "center"), (429, 435, "center")], r.width)

    panel = ctx.panel
    wrong = r.image("menu")
    delta = (r.width - 1280) // 2
    wrong[625:670, delta + 182 : delta + 277] = wrong[585:630, delta + 384 : delta + 479].copy()
    with r.steps(wrong):
        assert r.view(wrong).has("forbidden")
        with pytest.raises(Takeover, match="PipelineStopped"):
            panel.act("openMenu")
    missing = r.image("multi")
    missing[246:287, delta + 445 : delta + 515] = 0
    with pytest.raises(Takeover, match="IncompleteTowerRewards"):
        tower_screen.rewards(r.view(missing), tower_screen.Quote(11, 3, 20))


def _guild(r):
    ctx = r.context("GuildNPC", "window")
    with r.steps("landing", "center", "select", "rival", "returning") as taps:
        assert guild.npc(ctx, guild.NpcOptions()) == ctx.midnight
        ctx.panel.clean()
    assert len(taps[0]) == 5 and taps[0][0] > taps[0][2]
    _hits(taps[1:], [(605, 181, "center"), (259, 403, "center"), (1211, 685, "right")], r.width)
    assert ctx.receipt("attempts").values["left"] == 3
    assert ctx.receipt("attempts").values["ends"] == int(NOW.timestamp()) + 2 * 3600 + 37 * 60 + 16
    ctx = r.context("GuildNPC", "preview")
    with r.steps("newworld", "full", "switch", "fight", "opponent", "exit", "dismiss") as taps:
        assert guild.npc(ctx, guild.NpcOptions("preview", "3")) == ctx.midnight
        ctx.panel.clean()
    _hits(
        taps[1:],
        [
            (629, 181, "center"),
            (259, 403, "center"),
            (628, 469, "center"),
            (1122, 124, "center"),
            (1211, 685, "right"),
        ],
        r.width,
    )
    assert ctx.receipt("attempts").values["target"] == 3
    blocked = r.image("opponent")
    notice = scene("Notice", width=r.width)
    blocked[69:152, r.width // 2 - 160 : r.width // 2 + 160] = notice[
        69:152, r.width // 2 - 160 : r.width // 2 + 160
    ]
    with r.steps(blocked):
        with pytest.raises(Takeover, match="PipelineStopped"):
            ctx.panel.act("dismiss", guild._preview)
    delta = (r.width - 1280) // 2
    extra = r.image("opponent")
    extra[80:164, delta + 960 : delta + 1090] = notice[80:164, delta + 960 : delta + 1090]
    assert r.view(extra).has("news_close")
    with r.steps(extra):
        with pytest.raises((Takeover, UnknownPage)):
            ctx.panel.act("dismiss", guild._preview)

    # Reposition the two neighbouring labels as top-page titles to challenge the stop guard.
    cards = r.image("select")
    for x in (635, 1015):
        blocked = r.image("rival")
        blocked[5:60, delta + 110 : delta + 360] = cards[155:210, delta + x - 125 : delta + x + 125]
        assert r.view(blocked).has("danger")
        with r.steps(blocked):
            with pytest.raises(Takeover, match="PipelineStopped"):
                ctx.panel.act("inspect")

    ctx = r.context("GuildNPC", "inactive")
    with r.steps("full", "inactive", "dismiss") as taps:
        assert guild.npc(ctx, guild.NpcOptions()) == NOW + timedelta(minutes=40)
        ctx.panel.clean()
    _hits(taps, [(629, 181, "center"), (1211, 664, "right")], r.width)
    assert ctx.receipt("window").status == "unavailable"
    assert ctx.receipt("attempts") is None

    ctx = r.context("GuildNPC", "unverified")
    masked = r.image("switch")
    masked[209:260, delta + 91 : delta + 209] = 0
    with r.steps("full", masked, "dismiss") as taps:
        assert guild.npc(ctx, guild.NpcOptions()) < ctx.midnight
    _hits(taps, [(629, 181, "center"), (1211, 664, "right")], r.width)
    ctx = r.context("GuildSubjugation", "closed")
    with r.steps("landing", "center", "ask", "closed", "final") as taps:
        due = guild.subjugation(ctx, guild.SubjugationOptions())
        assert due == NOW.replace(day=26, hour=6)
        ctx.panel.clean()
    _hits(taps[1:], [(442, 118, "center"), (527, 434, "center"), (1211, 685, "right")], r.width)
    assert ctx.receipt("opening").status == "closed"


def replay(device, root):
    """The caller loads the reviewed OCR model onto a memory device."""
    with TemporaryDirectory() as tmp:
        seen = set()
        for width in (1280, 1680):
            r = Replay(device, root, tmp, width)
            _tower(r)
            _guild(r)
            seen.update(r.seen)
        return len(seen)
