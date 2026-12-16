"""Opt-in masked P3 evidence. No path, OCR text, account strip or source frame is exported."""

import argparse
import hashlib
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
import pytest

from sw_core import arena, boss, freebies, harvest, light, maze, mission
from sw_core.battle import MaaBattlePort
from sw_core.contracts import Policy, Takeover
from sw_core.foreground import Panel, View, Visit
from sw_core.state import Ledger, StateStore
from sw_core.vision import Reader
from tests.memory import active_ticket, device_for, scene
from tools.index_screenshots import classify, filenames

COHORT = "e31bb811bf45d14e833bef14a08ea5bbd99cc507aa4cbd155f0e59e00c09c3b8"


def candidates(root):
    files = set(filenames(root))
    albums = defaultdict(list)
    for path in sorted(files, key=lambda p: p.as_posix().casefold()):
        alias, phase = classify(path, files)
        if phase == "P3":
            albums[alias[0]].append(path)
    joined = "\n".join(p.as_posix() for k in sorted(albums) for p in albums[k])
    if hashlib.sha256(joined.encode()).hexdigest() != COHORT:
        raise ValueError("Re-audit P3 cohort before decoding")
    paths = {f"{k}{i}": root / p for k, items in albums.items() for i, p in enumerate(items)}
    assert len(paths) == 1209
    return paths


def regions():
    out = {}

    def allow(keys, *rects):
        for key in keys.split():
            out.setdefault(key, []).extend(rects)

    allow("m184 m188 m193", (670, 128, 228, 165), (1004, 380, 114, 148), (753, 326, 74, 68))
    allow("l3 l4", (525, 130, 230, 152), (848, 388, 114, 139), (604, 323, 74, 68))
    allow("m355 m353 m358 m359 m360 m361", (56, 177, 150, 43), (489, 174, 181, 67), (938, 244, 98, 397))
    allow("m1028 m1031 m1032 m1033 m1025 m1026", (914, 300, 199, 177), (795, 26, 469, 110))
    allow("m1029", (294, 172, 685, 345))
    allow("m1028 m1033", (1003, 624, 209, 46))
    allow("m355 m353 m358 m359 m360", (260, 181, 217, 56))
    allow("m389 m392", (1188, 154, 72, 28))
    allow("m386", (1099, 622, 162, 43))
    allow("m353 m358 m359 m360", (585, 0, 108, 43), (1200, 0, 60, 50))
    allow("m389 m392", (1125, 84, 60, 55), (730, 125, 384, 73))
    allow(
        "m394 m727",
        (544, 12, 192, 50),
        (330, 88, 108, 50),
        (40, 172, 180, 49),
        (23, 615, 227, 73),
        (1203, 3, 59, 48),
    )
    allow(
        "m396 m400",
        (553, 16, 176, 57),
        (255, 88, 273, 46),
        (249, 430, 280, 46),
        (268, 480, 538, 64),
        (545, 580, 190, 71),
        (1020, 30, 68, 61),
    )
    allow(
        "m398",
        (566, 126, 148, 49),
        (594, 244, 90, 54),
        (523, 337, 128, 109),
        (738, 343, 140, 94),
        (552, 485, 175, 76),
    )
    allow(
        "m386",
        (540, 120, 201, 54),
        (600, 249, 75, 51),
        (630, 298, 58, 35),
        (516, 437, 258, 56),
        (551, 528, 177, 77),
    )
    allow("d68", (620, 122, 606, 136))
    allow("d69", (342, 211, 68, 118))
    allow(
        "m337 m340 m343 m346 m158 m161 m166 m146 m151 m137 m993 m717",
        (65, 83, 240, 78),
        (140, 195, 1074, 153),
        (70, 354, 1144, 330),
    )
    allow("d13", (100, 82, 250, 78), (123, 194, 1310, 154), (123, 354, 1310, 330))
    allow("m295 m326 m796 m349", (294, 107, 710, 479))
    allow(
        "m1022 m1010 m83 m110 m111 m116",
        (555, 27, 181, 48),
        (310, 455, 255, 42),
        (1093, 35, 65, 65),
        (219, 14, 170, 36),
        (873, 415, 216, 53),
        (884, 474, 195, 50),
        (900, 522, 172, 37),
    )
    allow(
        "m135 m117 m1014 m1013 m1020 m1021",
        (472, 5, 333, 62),
        (1034, 85, 182, 62),
        (1063, 357, 182, 51),
        (1018, 437, 233, 123),
        (1018, 577, 235, 100),
    )
    allow("m1014 m1013 m1020 m1021", (28, 146, 81, 230))
    allow("m1017", (1134, 673, 139, 46))
    allow("m1018 m1009 m128 m115", (505, 79, 289, 154))
    allow("m1018 m1009", (1087, 180, 172, 70), (306, 631, 838, 68))
    allow("m128 m115", (1087, 588, 178, 76), (250, 533, 356, 96))
    allow(
        "m1012 m1016",
        (495, 22, 291, 66),
        (900, 87, 196, 44),
        (900, 261, 196, 44),
        (900, 438, 196, 44),
        (176, 435, 157, 42),
        (874, 470, 103, 90),
        (1080, 16, 85, 78),
    )
    allow("m112", (453, 21, 371, 144), (535, 618, 211, 79))
    allow(
        "p9",
        (592, 77, 155, 45),
        (135, 130, 180, 224),
        (1097, 82, 60, 52),
        (6, 661, 153, 49),
        (438, 143, 655, 310),
    )
    allow("m611 m617", (372, 350, 648, 100), (20, 589, 157, 59), (548, 74, 180, 47), (1004, 81, 75, 55))
    allow("m592", (366, 132, 648, 476))
    allow("m616", (307, 174, 676, 147), (439, 438, 176, 74), (663, 438, 176, 74))
    allow("m618", (498, 65, 291, 222))
    allow("m615", (282, 328, 709, 96), (498, 65, 291, 145))
    allow("m616", (548, 74, 180, 47))
    allow("m615 m616", (20, 589, 157, 59))
    allow("m617", (372, 450, 648, 100))
    allow("m618", (704, 326, 120, 68))
    allow("m619", (548, 74, 180, 47), (1004, 81, 75, 55), (20, 589, 157, 59), (372, 450, 648, 100))
    allow(
        "m843 m807 m811 m815",
        (6, 9, 121, 46),
        (866, 25, 322, 74),
        (281, 46, 149, 148),
        (748, 510, 495, 89),
        (773, 614, 219, 63),
        (378, 526, 238, 52),
        (110, 586, 498, 104),
    )
    allow(
        "m721 m713",
        (542, 34, 193, 53),
        (315, 245, 337, 57),
        (439, 333, 77, 46),
        (320, 470, 287, 55),
        (859, 542, 197, 52),
        (368, 537, 222, 61),
    )
    allow("m713", (544, 630, 194, 65))
    allow("m715", (730, 6, 544, 347))
    allow("m719", (840, 10, 182, 51), (565, 395, 693, 262))
    allow("m722", (570, 52, 200, 63), (266, 148, 814, 70), (689, 608, 184, 70))
    allow("m134", (789, 388, 124, 46), (1114, 357, 138, 66))
    allow("m124", (591, 394, 120, 39))
    allow("d87", (412, 74, 771, 175))
    allow("m387", (461, 248, 361, 61), (439, 397, 176, 77), (663, 397, 177, 77))
    allow(
        "m389 m392",
        (185, 48, 160, 50),
        (270, 232, 258, 47),
        (763, 222, 48, 46),
        (763, 267, 54, 32),
        (975, 226, 131, 59),
    )
    allow("m385 m390", (270, 115, 41, 24), (323, 75, 67, 66))
    allow("m580", (517, 211, 235, 52))
    allow("m420", (434, 249, 419, 66), (442, 396, 172, 78))
    allow(
        "m587 m571 m526 m562",
        (488, 58, 304, 52),
        (687, 650, 94, 56),
        (1034, 650, 226, 59),
        (16, 674, 164, 40),
    )
    allow("m587 m571 m562", (188, 249, 227, 109))
    allow("m526", (404, 301, 230, 116))
    allow(
        "m583 m588 m557 m527 m519 m586",
        (572, 27, 134, 41),
        (574, 99, 142, 45),
        (929, 169, 70, 42),
        (236, 200, 139, 122),
        (197, 500, 450, 132),
        (819, 512, 237, 103),
        (1073, 30, 68, 52),
    )
    allow(
        "m581",
        (439, 4, 373, 44),
        (11, 577, 617, 76),
        (1033, 456, 188, 110),
        (1032, 610, 188, 53),
        (137, 132, 376, 41),
        (200, 271, 247, 43),
    )
    allow("m560", (430, 62, 423, 217))
    allow("m582 m568 m549 m424", (503, 77, 274, 86), (399, 193, 483, 109))
    allow("m570", (499, 172, 290, 59), (457, 540, 383, 82), (863, 163, 70, 66))
    allow("m795 m775", (117, 79, 180, 50), (208, 341, 550, 84), (820, 205, 396, 208))
    allow("m297 m327 m793 m777", (512, 44, 258, 50), (151, 200, 365, 464))
    allow("m327", (650, 212, 485, 458))
    allow("m793 m777", (879, 121, 257, 53), (542, 210, 583, 457))
    allow("m300 m330 m794 m778 m779", (975, 427, 268, 276), (1219, 3, 49, 46))
    allow("m299 m303 m304", (470, 3, 342, 47))
    allow("m300", (660, 3, 150, 44))
    allow("m330 m794 m778 m779", (395, 3, 480, 46))
    allow("m719", (797, 59, 99, 43), (802, 98, 436, 57))
    allow("m713 m721", (544, 629, 194, 68))
    allow("m777 m327", (1133, 47, 37, 42))
    # Both the panel and result use the same 48 by 50 close control.
    repeat_exit = (1171, 77, 48, 50)
    allow(
        "m775 m795",
        (95, 77, 162, 51),
        repeat_exit,
        (510, 143, 48, 52),
        (565, 145, 111, 46),
        (611, 151, 142, 37),
        (752, 150, 36, 39),
        (820, 137, 398, 65),
        (235, 364, 391, 44),
        (814, 206, 410, 210),
    )
    allow(
        "m780 m782 m784 m785 m786 m306 m328 m791",
        (94, 77, 162, 52),
        (272, 79, 420, 48),
        (62, 144, 242, 53),
        (510, 143, 48, 52),
        (563, 142, 226, 53),
        (812, 145, 408, 54),
        repeat_exit,
    )
    allow("m780 m782 m784 m306 m328", (66, 588, 68, 72), (503, 585, 280, 76))
    allow(
        "m785 m786 m791",
        (67, 587, 207, 71),
        (577, 587, 210, 71),
        (312, 210, 232, 52),
        (344, 256, 178, 47),
        (293, 487, 266, 56),
        (145, 317, 571, 136),
    )
    allow("m1029", (928, 31, 173, 57), (802, 98, 146, 38), (1203, 26, 60, 63))
    allow("m387", (592, 77, 96, 55))
    allow("m386", (530, 120, 221, 54))
    allow("m355 m394", (585, 0, 108, 43), (1200, 0, 60, 50), (65, 83, 386, 62), (46, 177, 157, 42))
    allow("m394", (22, 612, 229, 77))
    allow("p7 p4", (209, 49, 132, 51), (1125, 84, 60, 55), (730, 125, 384, 73), (757, 215, 60, 369))
    allow("p8 p2 p3 l20", (546, 41, 190, 57), (496, 106, 281, 55), (407, 605, 480, 81))
    allow("p8", (250, 188, 779, 398))
    allow("p5", (452, 239, 370, 78), (540, 380, 200, 111))
    allow("m1034", (601, 288, 116, 95), (879, 593, 398, 124), (1, 605, 118, 113), (19, 267, 106, 103))
    allow("d83", (868, 377, 116, 95), (1065, 589, 430, 129))

    allow(
        "m306 m328 m797 m786 m791 m785 m780 m782 m773",
        (90, 78, 636, 52),
        (99, 139, 687, 63),
        (137, 205, 627, 367),
    )
    allow("m784", (88, 82, 710, 121), (329, 361, 261, 91))
    for previous, sample in (("m610", "m616"), ("m609", "m615"), ("m613", "m618")):
        allow(previous, *out[sample])
    return out


class Masked:
    def __init__(self, root):
        self.paths = candidates(root)
        self.allowed = regions()
        self.seen = set()

    def __call__(self, key):
        rects = self.allowed[key]
        try:
            src = cv2.imdecode(np.frombuffer(self.paths[key].read_bytes(), np.uint8), 1)
        except Exception:
            raise ValueError("Cannot decode P3 sample") from None
        if src is None:
            raise ValueError("Invalid image")
        if src.shape[:2] == (1080, 1920):
            src = cv2.resize(src, (1280, 720), interpolation=cv2.INTER_AREA)
        assert src.shape[:2] in ((720, 1280), (720, 1558)), (key, src.shape)
        result = np.zeros_like(src)
        for x, y, w, h in rects:
            assert 0 <= x < x + w <= src.shape[1] and 0 <= y < y + h <= 720
            result[y : y + h, x : x + w] = src[y : y + h, x : x + w]
        self.seen.add(key)
        return result


NOW = datetime(2026, 8, 11, 7, tzinfo=timezone.utc)
DEFAULT = Policy(20, False, False, 0, False, False, False)


class Replay:
    def __init__(self, root, tmp):
        self.images = Masked(root)
        self.tmp = Path(tmp)
        self.dev = device_for()
        result = self.dev.runtime.resource.post_ocr_model(root / "assets/resource/model/ocr").wait()
        assert result.succeeded

    def capture(self, image):
        driver = self.dev.driver
        driver.frames.clear()
        driver.frames.append(self.images(image) if isinstance(image, str) else image)
        return self.dev.runtime.observation()

    def view(self, domain, key, kind=""):
        return View(self.dev.manifest.activities[domain], self.capture(key), kind)

    @contextmanager
    def sequence(self, *keys, swipes=False):
        """Only substitute the memory controller's next frame, never a business check."""
        frames = [self.images(k) if isinstance(k, str) else k for k in keys]
        driver = self.dev.driver
        original = driver.click, driver.swipe
        taps = []

        def click(*event):
            taps.append(event)
            if len(taps) >= len(frames):
                return False
            driver.frames.clear()
            driver.frames.append(frames[len(taps)])
            return True

        self.capture(frames[0])
        driver.click = click
        if swipes:
            driver.swipe = click
        try:
            yield taps
            assert len(taps) == len(frames) - 1
        except Exception:
            print("Masked replay stopped at transition", len(taps) + 1, flush=True)
            raise
        finally:
            driver.click, driver.swipe = original


def world_boss(r):
    world = scene("World")
    entry = np.maximum(world, r.images("m124"))
    single = "m111 m117 m128 m112 m115 m116"
    triple = "m1022 m1014 m1013 m1020 m1021 m1017 m1018 m1012 m1009 m1010"
    for mode, keys, left, valid in (
        ("single", "m83 m117 m128 m112 m115 m110", 2, True),
        ("single", single, 0, True),
        ("triple", triple, 0, False),
        ("triple", triple, 0, True),
    ):
        store = StateStore(r.tmp, mode + str(valid) + str(left))
        if valid and mode == "triple":
            store.save(Ledger(0, active_ticket(NOW, "simulated"), None, 0))
        with r.sequence(entry, *keys.split(), *([world] if valid else [])):
            ctx = Visit(r.dev, "boss", "WorldBoss", store, DEFAULT, NOW)
            boss.reserve(store, ctx.task, True, NOW, ctx.panel.catalog)
            ctx = Visit(r.dev, "boss", "WorldBoss", store, DEFAULT, NOW)
            assert ctx.ledger.foreground[ctx.task] == 30
            if not valid:
                with pytest.raises(Takeover, match="UnverifiedEnergy"):
                    boss.visit(ctx, boss.Options(mode, True))
                assert store.read().pending and ctx.receipt("attempts").status == "observed"
                continue
            due = boss.visit(ctx, boss.Options(mode, True))
            ctx.panel.clean()
        row = store.read()
        assert row.pending is None and row.receipts[ctx.task]["attempts"].values["left"] == left
        assert row.foreground.get(ctx.task, 0) == 10 * left and (due == ctx.midnight) == (left == 0)
        assert row.paid_floor == (3 if mode == "triple" else 0)
        if left == 2:
            values = row.receipts[ctx.task]["attempts"].values
            assert values["energy"] == values["previous"] + 12 and values["cost"] == 10
        if mode == "triple":
            assert row.possible_credit and row.front_spent == 30
    assert [boss._left(r.view("boss", k)) for k in ("m83", "m110", "m111", "m116")] == [3, 2, 1, 0]
    assert boss._team(r.view("boss", "m135"), 1) == ((0,), 1)
    # Check the real tab OCR used for clicks as well as the counter parser.
    # All three teams in the captured triple are full, so render mixed labels.
    spec = r.dev.manifest.activities["boss"]
    for width in (1280, 1680):
        frame = np.full((720, width, 3), (24, 30, 38), np.uint8)
        sizes = (10, 19, 20)
        for i, n in enumerate(sizes, 1):
            x, y, _, _ = spec.reads[f"card{i}"].roi
            cv2.putText(
                frame,
                f"{n}/20",
                (x + 6, y + 26),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.87,
                (255, 255, 255),
                2,
                cv2.LINE_AA,
            )
        view = r.view("boss", frame, "ready")
        for i, n in enumerate(sizes, 1):
            assert boss._numbers(view, f"card{i}") == (n, 20)
            assert len(view.boxes(f"team{i}")) == 1
    with pytest.raises(Takeover):
        boss._score(r.view("boss", "m1016"), 3, rewards=True)


def centered(img, width):
    pad = (width - img.shape[1]) // 2
    return np.pad(img, ((0, 0), (pad, pad), (0, 0)))


def missions(r):
    for width in (1280, 1680):
        pages = [centered(r.images(key), width) for key in ("m337", "m340", "m343", "m346")]
        detail = centered(r.images("m295"), width)
        with r.sequence(scene("Island", width=width), *pages, detail, pages[-1], swipes=True) as inputs:
            ctx = Visit(
                r.dev, "mission", "DailyMission", StateStore(r.tmp, "mission" + str(width)), DEFAULT, NOW
            )
            ctx.panel.act("open")
            snapshot = mission.scan(ctx)
            assert snapshot.valid(NOW) and snapshot.rows["essence"].dungeon == "Fire"
            assert snapshot.rows["story"].target == 10 and snapshot.points == 0
            assert len(inputs) == 6
            assert all(len(e) == 5 and e[3] - e[1] == -164 for e in inputs[1:4])
            line = mission.visible(r.view("mission", pages[-1]))["essence"]
            x, y, w, h = line.button
            assert x <= inputs[4][0] < x + w and y <= inputs[4][1] < y + h
            assert 880 <= inputs[5][0] - (width - 1280) // 2 <= 1010 and 100 < inputs[5][1] < 198
    for k, score, claims, ready in (
        ("m158", 45, 0, set()),
        ("m161", 45, 2, set()),
        ("m146", 100, 4, {"luck_one"}),
        ("m151", 100, 5, set()),
        ("m137", 100, 5, {"luck_two", "essence"}),
        ("d13", 0, 0, {"login"}),
    ):
        v = r.view("mission", k)
        points, tiers = mission.rewards(v)
        assert points == score and sum(tiers.values()) == claims
        rows = mission.visible(v)
        assert {
            key for key, line in rows.items() if line.row.current == line.row.target and not line.row.claimed
        } == ready
    dark = r.view("mission", "m326")
    assert dark.spec.catalog["dungeons"][dark.match("dungeon")[1]] == "Dark"
    assert not r.view("mission", "m349").match("dungeon")
    quotes = [light._draw_quote(r.view("mission", k)) for k in ("m843", "m807", "m811", "m815")]
    assert all(q and q.low > q.cost > 0 and q.occupied < q.capacity for q in quotes)
    assert all(a.stock == b.stock + 1 for a, b in zip(quotes, quotes[1:]))
    assert light._candidate(r.view("mission", "m719"))
    name = light._name(r.view("mission", "m715"), "item_name")
    assert name and light._rune_quote(r.view("mission", "m721"), name)
    assert light._name(r.view("mission", "m722"), "result_name") == name
    assert light._name(r.view("mission", "m713"), "after_name") == name


def islands(r):
    for k, mana, gem, energy in (("m184", 3, 2, 1), ("m188", 3, 1, 0), ("m193", 2, 1, 1)):
        v = r.view("harvest", k)
        assert harvest._anchor(v)
        assert tuple(len(v.boxes(i)) for i in ("mana", "gem", "energy")) == (mana, gem, energy)
    assert harvest._anchor(r.view("harvest", "l3")) and not harvest._anchor(r.view("harvest", "l4"))
    for width in (1280, 1680):

        def composite(key):
            raw = r.images(key)
            pad = (raw.shape[1] - 1280) // 2
            return np.maximum(scene("Island", width=width), centered(raw[:, pad : pad + 1280], width))

        with r.sequence(composite("m184"), composite("m188")) as events:
            ctx = Visit(
                r.dev, "harvest", "IslandHarvest", StateStore(r.tmp, "island" + str(width)), DEFAULT, NOW
            )
            marker = ctx.panel.view("island").box("energy")
            assert harvest.visit(ctx, harvest.Options(True, False, False)) > NOW
            assert ctx.receipt("extractor").status == "collected" and not ctx.ledger.pending
            x, y, w, h = marker
            assert x <= events[0][0] < x + w and y <= events[0][1] < y + h


def social(r):
    def ctx_for(key):
        return Visit(r.dev, "freebies", "DailyFreebies", StateStore(r.tmp, key), DEFAULT, NOW)

    with r.sequence("m355", "m353"):
        ctx = ctx_for("incorrect")
        before = ctx.panel.view("friend_list")
        first = min(before.boxes("friend_give"), key=lambda b: b[1])
        with pytest.raises(Takeover, match="HeartNotVerified"):
            freebies._send(ctx, before, first, 0)
        assert ctx.ledger.pending and ctx.receipt("friends") is None
    with r.sequence("m353", "m358", "m359", "m360"):
        ctx = ctx_for("friends")
        view = ctx.panel.view("friend_list")
        for sent in range(3):
            on = view.boxes("friend_give")
            assert len(on) == 3 - sent
            view = freebies._send(ctx, view, min(on, key=lambda b: b[1]), sent)
            assert ctx.receipt("friends").values["sent"] == sent + 1
        assert len(view.boxes("friend_scroll")) == 4 and not ctx.ledger.pending
    with r.sequence("m394", "m396", "m398", "m400", "m727", scene("Island")):
        ctx = ctx_for("guild")
        p = ctx.panel
        assert p.view("members").has("badge")
        freebies._act(p, "attendance_open")
        view = p.view("attendance")
        assert all(freebies._number(view, k) > 0 for k in ("guild_energy", "guild_points"))
        freebies._act(p, "guild_claim", lambda v: not v.has("dim"))
        freebies._act(p, "guild_ack")
        freebies._act(p, "attendance_close", lambda v: v.has("dim") and not v.has("guild_claim"))
        assert p.view("members").has("checked")
        freebies._act(p, "social_close")
        p.clean()


def grants(r):
    p = Panel(r.dev, "freebies", lambda: None)
    with r.sequence("m1028", "m1029", "m1033"):
        wheel = p.view("wheel")
        balance = freebies._number(wheel, "wish_wallet")
        assert balance is not None and freebies._number(wheel, "wish_count") == 1
        freebies._act(p, "wish_ask", lambda v: v.has("wings") and freebies._number(v, "wish_count") == 1)
        assert freebies._one(p.view("prayer"), "wish_cancel")
        freebies._act(p, "wish_accept", lambda v: v.match("prayer_message") and not v.has("paid"))
        spent = p.view("spent")
        assert (
            freebies._number(spent, "wish_wallet") == balance and freebies._number(spent, "wish_count") == 0
        )
    assert not r.view("freebies", "m1032").has("wings")
    assert r.view("freebies", "d69").has("rift_open")
    crack = r.view("freebies", "d68")
    assert freebies._stock(crack) and crack.match("portal_free")
    with r.sequence("d87", "m387"):
        freebies._act(p, "news_follow", lambda v: v.match("gift_notice"))
        view = p.view("move")
        assert view.match("move_message") and not view.has("paid") and freebies._one(view, "move_cancel")
    posted = r.view("freebies", "m386")
    dispatch = freebies._number(posted, "gift_quantity")
    assert dispatch and posted.has("receipt_icon") and posted.has("gift_ack")
    with r.sequence("m389", "m392"):
        row = freebies._gift_row(p.view("mailbox"))
        assert row and row[1] == dispatch
        freebies._act(p, "mail_gift", lambda v: freebies._gift_row(v) == row, row[0])
        after = p.view("mailbox")
        assert not after.has("mail_label") and freebies._number(after, "mail_wallet") == row[2] + dispatch
    with r.sequence("p7", "p8"):
        assert freebies._act(p, "rewards_preview", freebies._bulk_controls) == "summary"
        summary = p.view("summary")
        assert (
            summary.has("rewards_collect")
            and summary.has("rewards_cancel")
            and not summary.has("unsafe_mail")
        )
        assert freebies._bulk_safe(summary)
    for width in (1280, 1680):
        img = centered(r.images("p8"), width)
        assert freebies._bulk_safe(r.view("freebies", img, "summary"))
        # Exercise the actual cancellation control. The next mailbox frame is supplied by the replay.
        with r.sequence(img, centered(r.images("p7"), width)) as events:
            left, top, w, h = p.view("summary").box("rewards_cancel")
            assert freebies._act(p, "rewards_cancel") == "mailbox"
            [(u, v)] = events
            assert left <= u < left + w and top <= v < top + h
        # Duplicate the checked slot to exercise a multi-item layout on both canvases.
        copy = img.copy()
        x = width // 2 - 346
        copy[192:302, x + 135 : x + 239] = img[192:302, x : x + 104]
        multiple = r.view("freebies", copy, "summary")
        assert len(multiple.boxes("bulk_check")) >= 2 and freebies._bulk_safe(multiple)
        # Inject only approved public symbols into the masked preview, never game originals.
        from sw_core.resources import BUNDLE

        for icon in ("rb_energy", "rb_dimension", "arena/wing_one"):
            sample = copy.copy()
            patch = cv2.imdecode(
                np.frombuffer((BUNDLE / "image/common" / (icon + ".png")).read_bytes(), np.uint8), 1
            )
            h, w = patch.shape[:2]
            left = width // 2 + 251
            sample[440 : 440 + h, left : left + w] = patch
            assert not freebies._bulk_safe(r.view("freebies", sample, "summary"))
        img[192:221, x : x + 37] = 0
        assert not freebies._bulk_safe(r.view("freebies", img, "summary"))
    with r.sequence("p4", "p5"):
        assert freebies._act(p, "rewards_preview", freebies._bulk_controls) == "no_mail"
        assert p.view("no_mail").has("rewards_ack")


def rivals_maze(r):
    for width in (1280, 1680):

        def centered_view(domain, key, kind=""):
            return r.view(domain, centered(r.images(key), width), kind)

        # The wing meter stays in the left HUD while the list moves with its panel.
        source = r.images("p9")
        image = centered(source, width)
        image[661:] = 0
        image[661:, : source.shape[1]] = source[661:]
        first = r.view("arena", image, "first")
        rows = arena._rivals(first, first.spec.catalog)
        assert arena._balance(first) == (10, 10) and rows["n1"].button and rows["n2"].seconds > 0
        for key, remaining, opened in (("m587", 5, 1), ("m571", 4, 1), ("m526", 2, 1), ("m562", 0, 0)):
            board = centered_view("maze", key)
            assert maze._lamps(board, board.spec.catalog) == remaining
            assert len(list(maze._tiles(board))) == opened

        def room(k):
            return maze._room(centered_view("maze", k), ("speed", "delay"))

        before, after = room("m583"), room("m588")
        assert before.rule == after.rule == "speed" and after.points == before.points + before.gain
        assert room("m527").rule == "delay" and not room("m586")
        for key in ("m582", "m568", "m549", "m424"):
            v = centered_view("maze", key)
            assert maze._pick(v, ("middle",), v.spec.catalog)
    start = r.view("arena", "m611", "again")
    end = r.view("arena", "m617", "again")
    assert arena._balance(start) == (14, 10) and arena._balance(end) == (13, 10)
    assert arena._rivals(start, start.spec.catalog)["n2"].button
    assert arena._rivals(end, end.spec.catalog)["n2"].seconds == 14 * 3600 + 59 * 60 + 43
    last = r.view("arena", "m592", "again")
    assert arena._rivals(last, last.spec.catalog)["n9"].button
    prep = r.view("maze", "m581", "ready")
    assert maze._quote(prep, before, prep.spec.catalog) == 5
    assert r.view("maze", "m560").has("choice")
    assert r.view("maze", "m570").has("rune_x")


def story(r):
    spec = r.dev.manifest.battle

    def read(key):
        return Reader(spec, r.capture(key)).read()

    from sw_core.commission import Commission
    from sw_core.gap import chapter_quote
    from tests.test_gap import daily, plan

    target = spec.targets["GarenOutskirts"]
    control = spec.commands[target.fight].control
    for index in ("m777", "m793"):
        image = r.images(index)
        assert chapter_quote(Reader(spec, r.capture(image)), target, control)[1] == 3
        image[338:453, 1010:1120] = 0
        with pytest.raises(Takeover, match="UnverifiedChapterProgress"):
            chapter_quote(Reader(spec, r.capture(image)), target, control)
    with r.sequence("m775", "m777", "m779", "m777", "m775", scene("Island")) as exit_taps:
        port = MaaBattlePort(r.dev)
        ready = port.act("prepare", port.read(), target="GarenOutskirts")
        assert port.act("leave", ready).kind == "idle"
        assert len(exit_taps) == 5
        assert 1219 <= exit_taps[2][0] < 1268 and 1133 <= exit_taps[3][0] < 1170
        x, y = exit_taps[4]
        assert 1171 <= x < 1219 and 77 <= y < 127
    with r.sequence("m775", "m777", "m779", "m780", scene("Island")) as taps:
        port = MaaBattlePort(r.dev)
        store = StateStore(r.tmp, "story")
        initial = store.save(Ledger(0, None, None, 0, daily=daily(NOW, story=0, essence=10)))
        due = Commission(port, store, DEFAULT, spec.catalog).visit(plan(initial, NOW), NOW)
        batch = store.read().batch
        assert batch.progress == 1 and batch.size == 10 and batch.cost == 3 and batch.mission_row == "story"
        assert due > NOW and store.read().protect_online
        assert 1017 < taps[1][0] < 1116 and 214 < taps[1][1] < 312
    for key, progress in (("m782", 4), ("m784", 9), ("m785", 10), ("m786", 10)):
        screen = read(key)
        screen.require(target="GarenOutskirts", progress=progress, done=progress)
        if progress < 10:
            assert screen.kind == "running"
        else:
            assert screen.kind == "result"
            screen.require(failed=0)
    from sw_core.gap import SingleRun

    solo = SingleRun(MaaBattlePort(r.dev))
    assert not solo._ready(r.view("gap", "m779"))
    assert not solo._won(r.view("gap", "m784"))
    assert read("m795").kind == "panel"
    stage = read("m327")
    stage.require(target="Dark", cleared=True, fight=True, price=6)
    read("m330").require(target="Dark", floor=stage.fields["floor"], price=6, size=10)
    assert "target" not in read("m300").fields
    for key, target in (("m306", "Fire"), ("m328", "Dark")):
        read(key).require(target=target, progress=1, size=10)
    read("m791").require(target="Dark", progress=10, size=10)


def maze_route(r):
    world = scene("World")
    entrance = np.maximum(world, r.images("m580"))
    with r.sequence(
        entrance, "m420", "m587", "m583", "m581", "m560", "m582", "m570", "m588", "m571", world
    ) as events:
        store = StateStore(r.tmp, "maze")
        # Distinct samples. The net change is incompatible with an isolated
        # 5-energy win. Exercise the concurrent path with an explicit synthetic
        # 8-energy background ticket, never inferred by the production code.
        batch = active_ticket(NOW, "simulated")
        store.save(Ledger(0, batch, None, 0))
        ctx = Visit(r.dev, "maze", "GuildMaze", store, DEFAULT, NOW)
        due = maze.visit(ctx, maze.Options(1, "speed", "stop", "left", chest_policy="order"))
        assert due == ctx.midnight and not ctx.ledger.pending
        ctx.panel.clean()
        receipt = ctx.receipt("lamps").values
        assert receipt["left"] == 4
        before = maze._energy(r.view("maze", "m587", "board"))
        after = maze._energy(r.view("maze", "m571", "board"))
        assert before[0] - after[0] == receipt["cost"] + 16
        solo = Visit(r.dev, "maze", "GuildMaze", StateStore(r.tmp, "no-batch"), DEFAULT, NOW)
        solo.begin("speed")
        with pytest.raises(Takeover, match="UnverifiedEnergy"):
            solo.debit(before, after, receipt["cost"])
        assert ctx.ledger.batch == batch and ctx.ledger.paid_floor == 3
        assert 408 < events[6][0] < 550 and 185 < events[6][1] < 255


def arena_route(r):
    with r.sequence("m611", "m616"):
        ctx = Visit(r.dev, "arena", "ArenaNPC", StateStore(r.tmp, "arena-mixed"), DEFAULT, NOW)
        with pytest.raises(Takeover, match="StaleWingBalance"):
            arena._fight(ctx, "again", "n2", 0)
        assert ctx.ledger.pending and not ctx.receipt("n2")
    with r.sequence("m611", "m610", "m613", "m609", "m617", "m616", "m618", "m615", "m619") as events:
        ctx = Visit(r.dev, "arena", "ArenaNPC", StateStore(r.tmp, "arena"), DEFAULT, NOW)
        assert arena._fight(ctx, "again", "n2", 0)
        assert ctx.receipt("n2").due - int(NOW.timestamp()) == 53983
        assert ctx.receipt("n2").values["wings"] == 13
        assert arena._fight(ctx, "again", "n3", 0)
        row = ctx.receipt("n3")
        assert row.status == "won" and row.values["wings"] == row.values["before"] - 1
        assert not ctx.ledger.pending and row.due - int(NOW.timestamp()) == 86388
        assert 916 < events[0][0] < 997 and 390 < events[0][1] < 445
        assert 916 < events[4][0] < 997 and 492 < events[4][1] < 546


def placements(r):
    """Check paid taps, selection and list motion with the real controls and a shifted panel."""
    from sw_core.gap import chapter_quote, same_quote

    for width in (1280, 1680):
        dx = (width - 1280) // 2

        def centered_panel(key):
            return centered(r.images(key), width)

        # The left team column and right purchase column stay against their
        # respective edges. Only the title floats above the center.
        for key, count, output, command in (
            ("m117", 1, "m1017", "start_one"),
            ("m1021", 3, "m1017", "start_three"),
        ):
            ready = r.images(key)
            frame = centered(ready, width)
            frame[74:] = 0
            frame[74:, :200] = ready[74:, :200]
            frame[74:, -390:] = ready[74:, -390:]
            movie = np.zeros_like(frame)
            movie[:, -390:] = r.images(output)[:, -390:]
            panel = Panel(r.dev, "boss", lambda: None)
            with r.sequence(frame, movie) as points:
                assert (
                    panel.act(
                        command, lambda v: boss._team(v, count) == ((panel.catalog["team"],) * count, count)
                    )
                    == "movie"
                )
                [(x, y)] = points
                assert width - 273 < x < width - 35 and 491 < y < 562

        panel = Panel(r.dev, "maze", lambda: None)
        with r.sequence(centered_panel("m582"), centered_panel("m570")) as taps:
            selection = maze._pick(panel.view("chest"), ("left",), panel.catalog)
            assert (
                panel.act(
                    "choose",
                    lambda v: maze._pick(v, ("left",), panel.catalog) == selection,
                    restrict=maze._bounds(selection[1]),
                )
                == "rune"
            )
            [(x, y)] = taps
            assert 408 < x - dx < 550 and 185 < y < 255

        # Keep source recognition independent of the narrow drag origin.
        panel = Panel(r.dev, "arena", lambda: None)
        original = centered_panel("m611")
        shifted = original.copy()
        shifted[150:500] = 0
        shifted[190:290] = original[350:450]
        with r.sequence(original, shifted, swipes=True) as events:
            initial = arena._names(panel.view("again"))
            name, box = initial[0]
            assert name and len(initial) == 1
            panel.act("againNext", lambda v: arena._names(v) == initial, restrict=arena._near(box))
            assert arena._names(panel.view("again"))[0][1][1] < box[1] - 120
            [(x, y, end_x, end_y, _)] = events
            assert x == end_x and y > end_y and box[0] <= x < box[0] + box[2]
        with r.sequence(np.maximum(original, scene("Pending", width=width))) as events:
            with pytest.raises(Takeover, match="PipelineStopped"):
                panel.act("againPick")
            assert not events

        # Preserve the right-aligned difficulty dropdown and move the list.
        spec = r.dev.manifest.battle
        title = centered_panel("m777")
        title[108:193] = 0
        title[108:193, -414:] = r.images("m777")[108:193, -414:]
        ready = centered_panel("m779")
        target = spec.targets["GarenOutskirts"]
        command = spec.commands[target.fight]
        with r.sequence(title, ready) as taps:

            def quote(frame):
                return chapter_quote(Reader(spec, frame), target, command.control)

            expected = quote(r.dev.runtime.observation())
            r.dev.runtime.checked(
                command, lambda frame: same_quote(expected, quote(frame)), restrict=expected[0]
            )
            [(x, y)] = taps
            assert 1017 < x - dx < 1116 and 214 < y < 312


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        r = Replay(args.root, tmp)
        for check in (
            islands,
            social,
            grants,
            rivals_maze,
            arena_route,
            maze_route,
            world_boss,
            missions,
            story,
            placements,
        ):
            seen = len(r.images.seen)
            check(r)
            print(f"P3 {check.__name__}: {len(r.images.seen) - seen} additional masked frames", flush=True)
        print(
            f"P3 replay passed: {len(r.images.seen)} distinct reviewed frames of {len(r.images.paths)} eligible candidates"
        )


if __name__ == "__main__":
    main()
