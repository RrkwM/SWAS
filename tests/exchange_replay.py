"""Opt-in replay of the reviewed Phase 4 shelf and workshop captures."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from sw_core import craft, exchange
from sw_core.contracts import Policy
from sw_core.exchange_plan import Options
from sw_core.exchange_shelf import _active, _cards, _headings, _inside, _shifted, offer
from sw_core.foreground import View, Visit
from sw_core.state import StateStore
from tests.memory import MemoryController

NOW = datetime(2026, 8, 11, 7, tzinfo=timezone.utc)
POLICY = Policy(20, False, False, 0, False, False, False)


class Replay:
    def __init__(self, device, root):
        assert isinstance(device.driver, MemoryController)
        self.dev, self.root = device, Path(root)
        self.seen = set()

    def image(self, domain, name, dx=0):
        path = self.root / domain / (name + ".png")
        src = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        assert src is not None and src.shape == (720, 1280, 3)
        self.seen.add((domain, name))
        if not dx:
            return src
        # Placement regression only. Keep the real panel intact at a wider center.
        out = np.zeros((720, 1280 + 2 * dx, 3), np.uint8)
        out[:, dx : dx + 1280] = src
        if (domain == "exchange" and name in ("island", "returned")) or (
            domain == "craft"
            and name
            in (
                "island",
                "selected",
                "closed",
                "back",
                "returned",
                "approach",
                "building",
                "unselect",
                "homeAgain",
                "pulse",
            )
        ):
            out[592:] = 0
            out[592:, -711:] = src[592:, -711:]
        return out

    def view(self, domain, name, kind="", dx=0):
        driver = self.dev.driver
        driver.frames.clear()
        driver.frames.append(self.image(domain, name, dx))
        return View(self.dev.manifest.activities[domain], self.dev.runtime.observation(), kind)

    @contextmanager
    def sequence(self, domain, task, stream, dx):
        frames = [self.image(domain, k, dx) for k in stream.split()]
        driver = self.dev.driver
        prev = driver.click, driver.swipe
        driver.frames.clear()
        driver.frames.append(frames[0])
        taps = []

        def event(*args):
            taps.append(args)
            if len(taps) >= len(frames):
                return False
            driver.frames.clear()
            driver.frames.append(frames[len(taps)])
            return True

        driver.click = driver.swipe = event
        try:
            with TemporaryDirectory() as td:
                ctx = Visit(self.dev, domain, task, StateStore(Path(td), "replay"), POLICY, NOW)
                yield ctx, taps
                ctx.panel.clean()
                assert not ctx.ledger.pending and not ctx.ledger.cycles
                assert len(taps) == len(frames) - 1
        finally:
            driver.click, driver.swipe = prev


def _route(r, task, stream, keys, dx=0):
    domain = "craft" if task == "WeeklyCraft" else "exchange"
    run = craft.visit if domain == "craft" else exchange.visit
    items = tuple(keys.split())
    with r.sequence(domain, task, stream, dx) as (ctx, actions):
        due = run(ctx, Options(items, dict.fromkeys(items, 1)))
        assert due > NOW and due.utcoffset() is not None
        assert list(ctx.ledger.receipts[task]) == list(items)
        for key in items:
            receipt = ctx.receipt(key)
            assert receipt.status == "quoted" and receipt.values["cost"] > 0, (key, receipt.status)
        return actions


def _shelf(r):
    for name, tab in [
        ("arena", "Honor"),
        ("medals", "Medal"),
        ("league", "League"),
        ("guild", "Guild"),
        ("ancientCr", "Crystal"),
        ("coins", "Coin"),
        ("tower", "Tower"),
    ]:
        view = r.view("exchange", name)
        assert _active(view) == tab and len(view.boxes("wallet" + tab)) == 1
    view = r.view("exchange", "crtail0")
    assert any(_inside(view, "prism", card) for card in _cards(view))
    assert not offer(view, "AncientRelic")
    assert not offer(r.view("exchange", "tower"), "HonorDevil")
    assert not offer(r.view("exchange", "coins"), "GuildEngraved")
    assert not offer(r.view("exchange", "guild"), "HonorRelic")
    assert not offer(r.view("exchange", "arena"), "HonorScroll")
    end = r.view("exchange", "honorTail0")
    labels = _headings(end)
    for name in ("honorTail1", "honorTail2"):
        assert not _shifted(labels, _headings(r.view("exchange", name)), 1, end.spec.catalog["geometry"])
    for tab, names in (
        ("Coin", "coTail0 coTail1"),
        ("Crystal", "crtail1"),
        ("Guild", "gTail2 gEnd0 gEnd1"),
        ("League", "leagueTail0"),
        ("Tower", "towerDecline"),
        ("Medal", "medalsAgain"),
    ):
        for name in names.split():
            view = r.view("exchange", name)
            assert _active(view) == tab and _cards(view)
            for item, spec in view.spec.catalog["items"].items():
                if spec["currency"] == tab:
                    assert offer(view, item) is None
    for name, item in (
        ("gTail1", "GuildEngraved"),
        ("medagain0", "MedalScroll"),
        ("medagain1", "MedalScroll"),
        ("medalCancel", "MedalScroll"),
    ):
        assert offer(r.view("exchange", name), item).left > 0


def _quotes(r, dx=0):
    for card, item, dialog, kind in [
        ("arena", "HonorDevil", "honorQuote", "single"),
        ("guild", "GuildRainbow", "guildQuote", "single"),
        ("honorPage2", "HonorScroll", "weeklyQuote", "multiple"),
        ("medalTail1", "MedalScroll", "medalquote", "multiple"),
        ("books", "GuildEngraved", "engraved", "multiple"),
        ("arena", "HonorRelic", "monthly", "multiple"),
        ("coins", "CoinPieces", "coinsQuote", "multiple"),
        ("ancientCr", "AncientRelic", "ancientCrQuote", "multiple"),
    ]:
        before = offer(r.view("exchange", card, dx=dx), item)
        assert before and before.left > 0, item
        view = r.view("exchange", dialog, kind, dx)
        result = exchange._quote(view, before)
        assert result and result.shelf == before, item
        x, y = exchange.center(result.button)
        assert 651 < x - dx < 748 and 517 < y < 648
        if item == "HonorDevil":
            assert not exchange._quote(r.view("exchange", "towerQuote", kind, dx), before)
        elif item == "HonorScroll":
            assert not exchange._quote(r.view("exchange", "medalquote", kind, dx), before)


def _craft(r, dx=0):
    keys = "Reappraisal AncientReappraisal"
    actions = _route(r, "WeeklyCraft", "island selected first special ancient closed returned", keys, dx)
    assert actions == [
        (828 + dx, 380),
        (968 + 2 * dx, 687),
        (349 + dx, 111),
        (130 + dx, 338),
        (1215 + dx, 56),
        (652 + dx, 320),
    ]
    # An unadorned workshop closer to the bottom of the island projects a larger facade.
    near = _route(
        r,
        "WeeklyCraft",
        "approach building default recipe otherRecipe unselect homeAgain",
        keys,
        dx,
    )
    assert near == [(909 + dx, 454), *actions[1:-1], (733 + dx, 394)]
    pulse = r.view("craft", "pulse", dx=dx)
    lab = craft.one(pulse, "lab")
    assert lab and craft._ground(pulse, lab) == (722 + dx, 383, 22, 22)
    for name in ("unsafe", "retained", "last", "more", "event", "second"):
        view = r.view("craft", name, dx=dx)
        assert not any(craft._recipe(view, key) for key in keys.split())
    for name in ("anchor", "via", "corner"):
        assert not r.view("craft", name, dx=dx).has("lab")
    back = _route(
        r,
        "WeeklyCraft",
        "island selected again last more retained unsafe regular back returned",
        "Reappraisal",
        dx,
    )
    assert back[:3] == actions[:3]
    assert back[3:6] == [(230 + dx, 268, 230 + dx, 498, 660)] * 3
    assert back[6:] == [(130 + dx, 223), *actions[-2:]]


def _routes(r, dx=0):
    actions = _route(
        r,
        "ExchangeShopWeekly",
        "island main tabs arena honorQuote honorDecline honorStable honorPage2 weeklyQuote weeklyDecline "
        "guild guildQuote guildDecline guild gTail0 books engraved engravedCancel medals medalsAgain medalTail0 "
        "medalquote medalTail0 returned",
        "HonorDevil HonorScroll GuildRainbow GuildEngraved MedalScroll",
        dx,
    )
    assert actions[0] == (1214 + 2 * dx, 685) and actions[-1] == (1227 + dx, 26)
    assert actions[1] == (107 + dx, 464)
    assert [actions[i] for i in (2, 9, 17)] == [(x + dx, 111) for x in (344, 944, 544)]
    assert [actions[i] for i in (3, 7, 10, 15, 20)] == [(x + dx, 294) for x in (703, 338, 703, 670, 904)]
    for i in (5, 12, 18):
        x, y, u, v, _ = actions[i]
        assert 227 <= x - dx < u - dx < 1268 and y == v == 273
    for i in (6, 13, 14, 19):
        x, y, u, v, _ = actions[i]
        assert 227 <= u - dx < x - dx < 1268 and y == v and 245 <= y <= 302
    for i in (4, 8, 11, 16, 21):
        x, y = actions[i]
        assert x == 882 + dx and y in {84, 128}
    monthly = _route(
        r,
        "ExchangeShopMonthly",
        "island main tabs arena monthly monthlyCancel crtail1 crtail0 ancientCr ancientCrQuote ancientCrDecline "
        "coins coinsQuote coinsDecline returned",
        "HonorRelic AncientRelic CoinPieces",
        dx,
    )
    assert monthly[:3] == actions[:3] and monthly[-1] == actions[-1]
    assert [monthly[i] for i in (5, 10)] == [(x + dx, 111) for x in (1144, 974)]
    assert [monthly[i] for i in (3, 8, 11)] == [(304 + dx, 294)] * 3
    for i in (6, 7):
        x, y, u, v, _ = monthly[i]
        assert 227 <= x - dx < u - dx < 1268 and y == v == 273
    for i in (4, 9, 12):
        assert monthly[i] == (882 + dx, 84)


def _medal_ripple(r, dx):
    # OCR jitter at the opening gutter changes the first heading by one pixel.
    from sw_core.exchange_shelf import _stationary

    initial = r.view("exchange", "medalStart", dx=dx)
    cfg = initial.spec.catalog["geometry"]
    labels = _headings(initial)
    assert labels == _headings(r.view("exchange", "medalRest", dx=dx))
    assert _stationary(labels, _headings(r.view("exchange", "medalPulse", dx=dx)), cfg)
    actions = _route(
        r,
        "ExchangeShopWeekly",
        "island main tabs medalStart medalPulse medalSlide medalBook medalOffer medalDone "
        "guild guildQuote guildDecline returned",
        "MedalScroll GuildRainbow",
        dx,
    )
    for idx, direction in ((3, 1), (4, -1), (5, -1)):
        x, y, u, v, _ = actions[idx]
        assert (u - x) * direction > 0 and y == v == 273
    assert actions[6:11] == [
        (856 + dx, 294),
        (882 + dx, 84),
        (944 + dx, 111),
        (703 + dx, 294),
        (882 + dx, 128),
    ]


def _reverse(r, dx):
    earlier = _route(
        r,
        "ExchangeShopWeekly",
        "island main totail1 tabs arena honorStable honorPage2 weeklyQuote weeklyDecline honorStable "
        "honorQuote honorDecline returned",
        "HonorScroll HonorDevil",
        dx,
    )
    assert earlier[2] == (573 + dx, 111, 873 + dx, 111, 520)
    x, y, u, v, _ = earlier[8]
    assert 227 <= x - dx < u - dx < 1268 and y == v == 273
    assert earlier[9] == (703 + dx, 294)
    later = _route(
        r,
        "ExchangeShopMonthly",
        "island main tabs totail0 coins coinsQuote coinsDecline returned",
        "CoinPieces",
        dx,
    )
    assert later[2] == (944 + dx, 111, 644 + dx, 111, 520)
    assert later[3] == (974 + dx, 111) and later[5] == (882 + dx, 84)


def replay(device, root):
    r = Replay(device, root)
    _shelf(r)
    for delta in (0, 200):
        _quotes(r, delta)
        _craft(r, delta)
        _routes(r, delta)
        _reverse(r, delta)
        _medal_ripple(r, delta)
        print(f"Exchange and craft {1280 + 2 * delta}x720 placement checks passed", flush=True)
    print(f"Exchange and craft: {len(r.seen)} masked captures, 16 quote-only routes passed", flush=True)
