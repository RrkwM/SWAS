"""Opt-in native timed shop replay. The caller supplies the OCR model and a memory controller."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
import pytest

from sw_core import magic
from sw_core import magic_view as visual
from sw_core.contracts import LedgerError, Policy, Takeover
from sw_core.cycles import Order, shop_window
from sw_core.foreground import View, Visit
from sw_core.state import Ledger, StateStore
from tests.memory import MemoryController, active_ticket

NOW = datetime(2026, 8, 11, 7, tzinfo=timezone.utc)
POLICY = Policy(20, False, False, 0, False, False, False)
LAND = {"dual", "guild", "back", "city", "aftercity", "afterguild"}
LAND.update({"freshLand", "freshSelection", "freshReturn", "doubleLand", "doubleSelection", "doubleReturn"})
LAND.update(f"other{i}" for i in range(4))
LAND.update(f"other{kind}{i}" for kind in ("Sel", "City") for i in range(5))
TIMERS = {f"timer{i}" for i in range(12)} | {"clockWide"}
SHELVES = {"gshelf", "gquote", "gcancel", "ggem", "gend", "ishelf", "iquote", "icancel", "iend"}


PURCHASE = ("trial", "payment", "sold", "received", "closed")
SHELVES.update(PURCHASE)
SHELVES.update({"freshShop", "freshDetail", "freshCancel", "doubleShop", "doubleDetail", "doubleCancel"})


class Replay:
    def __init__(self, device, root, tmp):
        assert isinstance(device.driver, MemoryController)
        self.device, self.root, self.tmp = device, root / "magic", tmp
        self.seen = set()

    def image(self, key, width):
        assert key in LAND | SHELVES | TIMERS
        file = self.root / (key + ".png")
        assert file.resolve().parent == self.root.resolve()
        frame = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), 1)
        assert frame.shape == (720, 1280, 3)
        self.seen.add(key)
        if width == 1280:
            return frame
        delta = width - 1280
        wide = np.zeros((720, width, 3), np.uint8)
        if key in LAND:
            # Keep the island in the middle and the toolbar on the right edge.
            wide[102:590, 136 + delta // 2 : 1039 + delta // 2] = frame[102:590, 136:1039]
            wide[592:, 569 + delta :] = frame[592:, 569:]
        else:
            # The shelf docks to the right. The quote moves with the free area on its left.
            wide[:, 771 + delta :] = frame[:, 771:]
            wide[107:, 100 + delta // 2 : 704 + delta // 2] = frame[107:, 100:704]
            if key == "payment":
                wide[180:524, 244 + delta // 2 : 1034 + delta // 2] = frame[180:524, 244:1034]
        return wide

    @contextmanager
    def sequence(self, width, *keys):
        driver = self.device.driver
        original = driver.click, driver.frames.copy()
        frames = [self.image(k, width) if isinstance(k, str) else k for k in keys]
        taps = []

        def click(x, y):
            taps.append((x, y))
            if len(taps) >= len(frames):
                return False
            driver.frames.clear()
            driver.frames.append(frames[len(taps)])
            return True

        try:
            driver.frames.clear()
            driver.frames.append(frames[0])
            driver.click = click
            yield taps
            assert len(taps) == len(frames) - 1
        finally:
            driver.click, driver.frames = original

    def ctx(self, name, mode="guild", background=False):
        store = StateStore(self.tmp, name)
        if background:
            store.save(Ledger(0, active_ticket(NOW), None, 0))
        return Visit(self.device, "magic", "MagicShop" + mode.title(), store, POLICY, NOW)

    def view(self, image):
        with self.sequence(1280, image):
            return View(self.device.manifest.activities["magic"], self.device.runtime.observation(), "")


def _shops(r, width):
    delta = width - 1280
    for mode, route, slot, seconds, x, y in (
        ("guild", ("dual", "guild", "gshelf", "gquote", "gcancel", "afterguild"), 6, 19744, 1068, 462),
        ("island", ("afterguild", "city", "ishelf", "iquote", "icancel", "aftercity"), 4, 3598, 842, 382),
    ):
        with r.sequence(width, *route) as taps:
            ctx = r.ctx(mode + str(width), mode, background=width == 1680)
            first = visual.building(ctx.panel.view("land"), mode)
            due = magic.visit(ctx, magic.Options(mode, (("UnknownScroll", 1),)))
            assert due == NOW + timedelta(seconds=seconds)
            assert not ctx.ledger.pending and not ctx.ledger.cycles
            assert ctx.ledger.protect_online == (width == 1680)
            ctx.panel.clean()
            record = ctx.receipt("quote_UnknownScroll")
            assert record.status == "quoted" and record.due == int(due.timestamp())
            assert record.values["quantity"] == 5 and record.values["slot"] == slot
            assert 0 < record.values["cost"] < record.values["before_min"] < record.values["before_max"]
            assert taps[0] == visual.center(first)
            assert 925 < taps[1][0] - delta < 1008 and 655 < taps[1][1] < 706
            assert taps[2] == (delta + x, y)
            assert 450 < taps[3][0] - delta // 2 < 532 and 530 < taps[3][1] < 614
            assert 1204 < taps[4][0] - delta < 1262 and 30 < taps[4][1] < 88


def _next_shelf(r, width):
    # A newly rolled shelf uses the same tile, different quantities and different prices.
    dx = width - 1280
    for key, units, price, elapsed in (
        ("fresh", 8, 31300, (0, 3, 11, 16, 21, 27)),
        ("double", 10, 42800, (0, 5, 10, 16, 20, 25)),
    ):
        route = tuple(key + suffix for suffix in ("Land", "Selection", "Shop", "Detail", "Cancel", "Return"))
        ctx = r.ctx(key + str(width), "island")
        with r.sequence(width, *route) as taps:
            ctx.clock = lambda times=elapsed, events=taps: NOW + timedelta(seconds=times[len(events)])
            due = magic.visit(ctx, magic.Options("island", (("UnknownScroll", 1),)))
            receipt = ctx.receipt("quote_UnknownScroll")
            assert receipt.status == "quoted" and receipt.due == int(due.timestamp())
            assert (receipt.values["quantity"], receipt.values["cost"], receipt.values["slot"]) == (
                units,
                price,
                3,
            )
            assert not ctx.ledger.pending and not ctx.ledger.cycles
            ctx.panel.clean()
            assert taps[2] == (1179 + dx, 237)
            assert taps[3] == (492 + dx // 2, 555)

    # Swap badges between real offers. Neither a prefix nor a partial suffix is proof of quantity.
    for detail, other in (("freshDetail", "doubleDetail"), ("doubleDetail", "freshDetail")):
        mismatch = r.image(detail, width)
        badge = np.s_[255:280, 1180 + dx : 1222 + dx]
        mismatch[badge] = r.image(other, width)[badge]
        view = r.view(mismatch)
        shelf, _ = visual.read(view, "island")
        assert visual.quote(view, shelf, "UnknownScroll", 3) is None


def _receipt(r, width, *, changed=False):
    ctx = r.ctx(f"paid-{width}-{changed}")
    before = r.image("gquote", width)
    view = r.view(before)
    shelf, seconds = visual.read(view, "guild")
    offer = visual.quote(view, shelf, "UnknownScroll", 6)
    assert offer and offer.held > 0
    order = Order(offer.item, "mana", 1, offer.cost, shelf.wallet.low, 1)
    options = magic.Options("guild", ((offer.item, 1),), False, offer.cost)
    window = shop_window(ctx, seconds, ctx.panel.catalog["shops"]["guild"]["period"])
    images = [before, "gcancel"]
    if changed:
        # The same button and wallet remain visible, but the amount has changed before the input.
        x = (width - 1280) // 2
        incoming = r.image("iquote", width)
        before[592:624, 234 + x : 349 + x] = incoming[558:590, 234 + x : 349 + x]
        images = [before]
    with r.sequence(width, *images) as taps:
        with pytest.raises(Takeover):
            magic._checkout(ctx, window, options, shelf, offer, order)
        assert taps == ([] if changed else [visual.center(offer.buy)])
        assert ctx.store.read().pending and not ctx.ledger.cycles
        with pytest.raises(LedgerError, match="Pending"):
            Visit(r.device, "magic", ctx.task, ctx.store, POLICY, NOW)


def _purchase(r, width):
    ctx = r.ctx("purchase-" + str(width))
    view = r.view(r.image(PURCHASE[0], width))
    shelf, remaining = visual.read(view, "guild")
    offer = visual.quote(view, shelf, "UnknownScroll", 6)
    assert offer and offer.quantity == 5
    order = Order(offer.item, "mana", 1, offer.cost, shelf.wallet.low, 1)
    options = magic.Options("guild", ((offer.item, 1),), False, offer.cost)
    window = shop_window(ctx, remaining, ctx.panel.catalog["shops"]["guild"]["period"])
    # The five independent native samples were captured at different points in one countdown.
    elapsed = (0, 85, 96, 156, 159)
    with r.sequence(width, *PURCHASE) as taps:
        ctx.clock = lambda: NOW + timedelta(seconds=elapsed[len(taps)])
        magic._checkout(ctx, window, options, shelf, offer, order)
        assert ctx.store.read().pending is None
        assert ctx.ledger.cycles[ctx.task].spent == {"mana": offer.cost}
        assert ctx.receipt("slot_6").values["received"] == offer.held + 5
        shift = (width - 1280) // 2
        assert taps[0] == visual.center(offer.buy)
        for i, (x, y) in enumerate(((530 + shift, 439), (1068 + shift * 2, 468), (383 + shift, 588)), 1):
            assert visual.close_to(taps[i], (x, y), 2)


def _reject(r):
    assert not visual.selected(r.view("guild"), "island")
    assert not visual.selected(r.view("city"), "guild")
    assert visual.building(r.view("back"), "guild")
    with pytest.raises(Takeover, match="WrongShop"):
        visual.read(r.view("gshelf"), "island")
    for key, mode, seconds in (("gend", "guild", 19732), ("iend", "island", 3581)):
        shelf, left = visual.read(r.view(key), mode)
        assert left == seconds and len(shelf.places) == (8 if mode == "guild" else 12)
    for x, y, w, h in ((204, 592, 29, 33), (244, 175, 210, 43), (130, 480, 230, 43), (1080, 403, 49, 40)):
        masked = r.image("gquote", 1280)
        masked[y : y + h, x : x + w] = 0
        view = r.view(masked)
        shelf, _ = visual.read(view, "guild")
        assert visual.quote(view, shelf, "UnknownScroll", 6) is None
    view = r.view("ggem")
    shelf, _ = visual.read(view, "guild")
    assert not visual.quote(view, shelf, "UnknownScroll", 6)
    gem = visual.quote(view, shelf, "AccuracyGem", 7)
    assert gem and gem.members[0] < gem.members[1] and gem.quantity == 1
    assert gem.cost > 0


def _more(r):
    for width in (1280, 1680):
        assert visual.countdown(r.view(r.image("clockWide", width))) == ("00", "57", "46")
    for i, seconds in enumerate((28, 27, 26, 25, 24, 23, 22, 21, 20, 19, 19, 18)):
        view = r.view(f"timer{i}")
        assert visual.countdown(view) == ("00", "04", str(seconds))
    for i in range(4):
        view = r.view(f"other{i}")
        for mode in ("guild", "island"):
            assert visual.pair(view, mode)
            assert not visual.selected(view, mode, just_picked=True)
    for i in range(5):
        for key, mode in (("otherSel", "guild"), ("otherCity", "island")):
            view = r.view(f"{key}{i}")
            assert visual.selected(view, mode, just_picked=True)
    for mode, missing, selection, shelf in (
        ("guild", (603, 121, 675, 201), "otherSel2", "gshelf"),
        ("island", (600, 292, 808, 463), "otherCity2", "ishelf"),
    ):
        land = r.image("other1", 1280)
        x0, y0, x1, y1 = missing
        land[y0:y1, x0:x1] = 0
        other = "guild" if mode == "island" else "island"
        assert not visual.building(r.view(land), other)
        with r.sequence(1280, land, selection, shelf) as taps:
            ctx = r.ctx(mode + "single", mode)
            assert magic._open(ctx.panel, mode)
            assert len(taps) == 2 and taps[0] == visual.center(visual.building(r.view(land), mode))


def replay(device, root):
    with TemporaryDirectory() as temp:
        r = Replay(device, Path(root), Path(temp))
        _more(r)
        _reject(r)
        for width in (1280, 1680):
            _purchase(r, width)
            _shops(r, width)
            _next_shelf(r, width)
            _receipt(r, width)
        _receipt(r, 1280, changed=True)
        assert r.seen == LAND | SHELVES | TIMERS
        return len(r.seen)
