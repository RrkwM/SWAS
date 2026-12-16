"""Opt-in P2 regression. No account areas, manifests of private names or images are exported."""

import argparse
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

from tools.index_screenshots import classify, filenames

COHORT = "22150300eecba9d936b2796a98b45e4b0890bbc2377f390072a2767f26f7cf4d"


def candidates(root):
    files = set(filenames(root))
    albums = defaultdict(list)
    for path in sorted(files, key=lambda p: p.as_posix().casefold()):
        alias, phase = classify(path, files)
        if phase == "P2":
            albums[alias[0]].append(path)
    joined = "\n".join(p.as_posix() for k in sorted(albums) for p in albums[k])
    if hashlib.sha256(joined.encode()).hexdigest() != COHORT:
        raise ValueError("Re-audit P2 cohort before decoding")
    paths = {f"{k}{i}": root / p for k, items in albums.items() for i, p in enumerate(items)}
    assert len(paths) == 202
    for key in ("p1", "m88"):
        del paths[key]
    return paths


def redacted(paths, key):
    src = cv2.imdecode(np.frombuffer(paths[key].read_bytes(), np.uint8), 1)
    if src is None:
        raise ValueError("Invalid frame")
    if src.shape[:2] == (1080, 1920):
        src = cv2.resize(src, (1280, 720), interpolation=cv2.INTER_AREA)
    width = 1558 if key.startswith("d") else 1280
    if src.shape[:2] != (720, width):
        raise ValueError((key, src.shape))
    out = np.zeros_like(src)
    # No account or chat regions. Include only audited titles for preparation and floor selection.
    if key in {"m114", "m124", "m128", "m106", "m107", "m117", "m133", "r11", "t15", "t17"}:
        out[3:47, 458:787] = src[3:47, 458:787]
        out[12:47, 1229:1260] = src[12:47, 1229:1260]
    if key in {"m18", "m53", "m55", "r18"}:
        out[440:512, 666:838] = src[440:512, 666:838]
    if key in {
        "r10",
        "r17",
        "m96",
        "m103",
        "m104",
        "m105",
        "m115",
        "m125",
        "m140",
        "r14",
        "m89",
        "m90",
        "m113",
        "m119",
        "m136",
        "m98",
        "m99",
        "m118",
        "m121",
        "m139",
        "r16",
        "r4",
        "r5",
    }:
        out[255:604, 818:1226] = src[255:604, 818:1226]
    if key in {"m5", "m64", "m42", "r8"}:
        out[625:685, 365:528] = src[625:685, 365:528]
    if key in {"m71", "m35", "m47", "m83", "r2", "r7"}:
        out[19:54, 1228:1259] = src[19:54, 1228:1259]
    if key in {"t1", "t2", "t8", "t14", "t18", "m85", "m130", "r3"}:
        for x, y, w, h in [
            (1139, 53, 26, 28),
            (524, 47, 232, 38),
            (300, 245, 165, 43),
            (485, 239, 34, 48),
            (300, 240, 170, 403),
            (668, 214, 198, 445),
        ]:
            out[y : y + h, x : x + w] = src[y : y + h, x : x + w]
    rectangles = [(945, 605, 278, 70)]
    if key in {"m87", "m110", "m122", "m127", "m132", "l4", "c4", "p0", "p2", "t11"}:
        pass
    elif key.startswith("d"):
        if key in {"d2", "d3", "d4"}:
            rectangles.extend(
                [(1076, 87, 188, 50), (1435, 11, 31, 35), (939, 618, 171, 49), (1298, 618, 170, 49)]
            )
            for x in (443, 717, 992, 1266) if key == "d2" else (578, 1266):
                rectangles.extend(
                    [
                        (x - 80, 205, 160, 35),
                        (x - 45, 430, 90, 34),
                        (x - 47, 512, 94, 38),
                        (x - 105, 372, 216, 46),
                        (x - 92, 460, 185, 44),
                    ]
                )
    else:
        rectangles.extend(
            [
                (95, 76, 152, 52),
                (276, 83, 268, 36),
                (1168, 74, 64, 60),
                (210, 155, 89, 39),
                (492, 140, 304, 60),
                (853, 144, 346, 50),
                (65, 582, 72, 78),
                (558, 595, 178, 59),
                (320, 212, 222, 48),
                (295, 260, 276, 45),
                (575, 369, 127, 40),
                (195, 497, 472, 47),
                (970, 337, 230, 58),
                (236, 365, 386, 44),
                (615, 121, 520, 58),
                (670, 573, 210, 83),
                (1000, 565, 126, 95),
                (987, 427, 57, 55),
                (1068, 496, 121, 46),
                (1043, 541, 147, 47),
                (135, 193, 158, 59),
                (822, 270, 82, 68),
                (890, 607, 340, 64),
                (385, 343, 124, 53),
                (386, 439, 126, 53),
                (504, 311, 53, 51),
                (952, 338, 60, 60),
                (1073, 345, 125, 43),
                (278, 488, 428, 45),
                (577, 620, 196, 49),
                (332, 207, 622, 117),
                (496, 330, 293, 48),
                (437, 393, 182, 123),
            ]
        )
    for x, y, w, h in rectangles:
        out[y : y + h, x : x + w] = src[y : y + h, x : x + w]
    return out


def labels():
    groups = {}

    def add(name, **sets):
        for album, indices in sets.items():
            for i in indices:
                k = album + str(i)
                assert k not in groups
                groups[k] = name

    add("panel", c=[0, 1], m=[135], r=[9], t=[12, 19])
    add("store", d=[2, 3, 4])
    add("unsafe", l=[0], m=[91, 92, 93, 94, 95, 112, 134], t=[4, 16])
    add("bag_menu", l=[3], m=[5, 42, 49, 51, 60, 61, 64, 65, 66, 67, 68, 73, 74, 77, 78, 79, 80], r=[1, 8])
    add("bag", m=[2, 7, 35, 47, 58, 59, 71, 72, 83, 84], r=[2, 7])
    add("bag_quote", m=[4, 46, 48, 81, 82], r=[13])
    add("preset", m=[6, 34, 36, 37, 38, 39, 40, 41, 43, 45, 52, 62, 63, 75, 76], r=[0])
    add("quality", m=[18, 53, 55], r=[18])
    add("full", m=[19], r=[6])
    add("floors", m=[85, 130], r=[3], t=[1, 2, 8, 14, 18])
    add("result", m=[89, 90, 96, 103, 104, 105, 113, 115, 119, 125, 136, 140], r=[10, 14, 17])
    add("running", m=[97, 100, 102, 108, 109, 111, 116, 120, 126, 129], r=[15])
    add("ready", m=[106, 107, 114, 117, 124, 128, 133], r=[11], t=[15, 17])
    add("selection", m=[98, 99, 118, 121, 139], r=[4, 5, 16])
    add("result_quote", m=[123, 138], r=[12])
    return groups


def replay(root):
    from sw_core.vision import Reader
    from tests.memory import device_for

    paths = candidates(root)
    expected = labels()
    assert len(paths) == 200 and set(expected) <= paths.keys()
    dev = device_for()
    runtime = dev.runtime
    assert runtime.resource.post_ocr_model(root / "assets/resource/model/ocr").wait().succeeded
    spec = dev.manifest.battle
    counts = Counter()
    samples = {}
    sold = {"r10", "r17", "m96", "m103", "m104", "m105", "m115", "m125", "m140"}
    for key in paths:
        dev.driver.frames.clear()
        dev.driver.frames.append(redacted(paths, key))
        try:
            reader = Reader(spec, runtime.observation())
            screen = reader.read()
            kind = screen.kind
            assert kind == expected.get(key, "unknown"), (key, kind)
            counts[kind] += 1
            if kind == "result":
                screen.require(sold=key in sold)
                if key in {"m140", "r17"}:
                    assert "progress" not in screen.fields
                else:
                    screen.require(progress=screen.number("done", 1))
                    assert screen.number("failed") <= screen.number("done") <= screen.number("size")
            if kind == "selection":
                if key in {"m118", "m121", "m139", "r16"}:
                    screen.require(selected=True, sold=False)
                else:
                    screen.require(sold=True)
                    assert "selected" not in screen.fields
            if kind == "store":
                from sw_core.refill import RefillUI

                ui = RefillUI(dev.farm_port)
                product = ui._shop(reader, "Crystal", "IV")
                if key == "d4":
                    assert product is None
                else:
                    quote, rect = product
                    quote.require(
                        currency="Crystal",
                        product="energy",
                        tier="IV",
                        gain=500,
                        cost=150,
                        quantity=1,
                        energy=3870,
                        balance=2367,
                    )
                    assert "remaining" not in quote.fields
                    assert (rect[0] > 1100) == (key == "d2")
                offers = reader.offers()
                assert ("IV" in offers) == (key in {"d2", "d3"})
                if "IV" in offers:
                    assert offers["IV"]["gain"] == 500 and offers["IV"]["cost"] == 150
            samples[key] = screen
        except Exception as exc:
            raise AssertionError((key, str(exc))) from None
    assert not dev.driver.inputs
    samples["c0"].require(luck=0)
    samples["c1"].require(pool="dimension", energy=1361, capacity=1150)
    assert "luck" not in samples["c1"].fields
    samples["m135"].require(luck=440, energy=3865, capacity=500)
    samples["m130"].require(cleared=True, price=9)
    assert "highest" not in samples["m130"].fields
    samples["m114"].require(checked=True, price=9, size=30)
    samples["m124"].require(checked=False, price=9, size=10)
    samples["m97"].require(luck=365, done=30, moon=True)
    samples["m113"].require(luck=356, done=30, failed=1, sold=False)
    samples["m96"].require(done=15, size=30, reason="full", sold=True)
    for before, selection, confirm, after, count in [
        ("m35", "m5", "m4", "m47", 30),
        ("m71", "m64", "m81", "m83", 11),
    ]:
        samples[selection].require(count=count)
        samples[confirm].require(count=count, scope="bag")
        assert samples[before].number("count") - samples[after].number("count") == count
    print("P2 cohort=202 excluded=2", dict(counts), flush=True)
    list_controls(paths, dev)
    sequences(paths, dev)


def list_controls(paths, dev):
    """Move the whole panel, including its OCR rows. Check actual native input points."""
    from sw_core.vision import Reader

    spec = dev.manifest.battle
    panel = redacted(paths, "m130")
    driver = dev.driver
    for width in (1280, 1680):
        shift = (width - 1280) // 2
        canvas = np.zeros((720, width, 3), dtype=np.uint8)
        canvas[:, shift : shift + 1280] = panel
        driver.frames.clear()
        driver.frames.append(canvas)
        reader = Reader(spec, dev.runtime.observation())
        page = reader.read()
        page.require(cleared=True, price=9, region="Cairos", fight=True)
        assert reader.match("stage_rows") and page.fields["rows"]

        def guard(frame):
            return Reader(spec, frame).read() == page

        # The repeated page proves the click hit the control, not entry into a new dungeon.
        for target, top in (("Giant", 240), ("Dragon", 355), ("Necropolis", 470), ("Spirit", 580)):
            command = spec.commands[spec.targets[target].select]
            hits = []

            def click(x, y):
                hits.append((x - shift, y))
                return True

            driver.click = click
            dev.runtime.checked(command, guard)
            [(x, y)] = hits
            assert 295 <= x < 475 and top <= y < top + 54, (width, target, x, y)
        for name in ("probe_bottom", "more_stages"):
            hits = []

            def swipe(x, y, ex, ey, duration):
                hits.append((x - shift, y, ex - shift, ey))
                return duration > 0

            driver.swipe = swipe
            dev.runtime.checked(spec.commands[name], guard)
            [(x, y, ex, ey)] = hits
            left, right = (840, 951) if name == "probe_bottom" else (290, 480)
            assert left <= x < right and left <= ex < right and 570 <= y <= 655 and 220 <= ey <= 350, (
                width,
                name,
                hits,
            )
    print("P2 lower rows and vertical swipes passed at 1280/1680", flush=True)


def sequences(paths, dev):
    from datetime import datetime, timezone
    from tempfile import TemporaryDirectory

    from msgspec.structs import replace

    from sw_core.commission import Commission
    from sw_core.contracts import Policy, Takeover
    from sw_core.planning import Plan
    from sw_core.services import Services
    from sw_core.state import Batch, StateStore
    from tests.memory import scene

    def use(key):
        dev.driver.frames.clear()
        dev.driver.frames.append(scene("Island") if key == "idle" else redacted(paths, key))

    def change(*steps):
        queue = list(steps)

        def hit(x, y):
            if not queue:
                return False
            key, rect = queue.pop(0)
            a, b, w, h = rect
            if not (a <= x < a + w and b <= y < b + h):
                print("Replay click outside expected control", (x, y), rect, flush=True)
                return False
            use(key)
            return True

        dev.driver.click = hit
        return queue

    port = dev.farm_port
    use("m135")
    swipes = []

    def scroll(x, y, x2, y2, duration):
        swipes.append((x, y, x2, y2))
        if not (
            840 <= x <= 950 and 614 <= y <= 650 and 840 <= x2 <= 950 and 230 <= y2 <= 291 and duration > 0
        ):
            return False
        use("t1" if len(swipes) == 1 else "t2")
        return True

    dev.driver.swipe = scroll
    steps = change(
        ("m130", (970, 337, 230, 58)),
        ("m124", (1027, 609, 76, 41)),
        ("m114", (987, 427, 57, 55)),
        ("m129", (1043, 541, 147, 47)),
        ("idle", (1175, 80, 44, 44)),
    )
    with TemporaryDirectory() as tmp:
        store = StateStore(Path(tmp), "opening")
        runner = Commission(port, store, Policy(20, False, False, 0, False, False, False), {})
        now = datetime.now(timezone.utc)
        try:
            due = runner.visit(Plan("Native", "Giant", "lucky", size=30), now)
        except Exception:
            print("Opening progress", len(steps), swipes, flush=True)
            raise
        batch = store.read().batch
        assert not steps and len(swipes) == 2 and batch.status == "running" and batch.ticket
        assert batch.pre_energy == 3865 and batch.pre_luck == 440 and batch.progress == 1
        assert batch.cost == 9 and batch.size == 30 and due > now and port.source.kind == "idle"
    port.reset_visit()
    # This frame includes a visible start button beneath a team overlay.
    use("t16")
    assert port.read().kind == "unsafe"
    use("m19")
    port.reset_visit()
    full = port.read()
    steps = change(
        ("m35", (526, 434, 1, 1)),
        ("m42", (955, 341, 52, 54)),
        ("m6", (390, 348, 112, 44)),
        ("m5", (624, 631, 102, 43)),
        ("m4", (391, 445, 112, 41)),
        ("m18", (526, 445, 1, 1)),
        ("m47", (527, 476, 1, 1)),
    )
    with TemporaryDirectory() as tmp:
        store = StateStore(Path(tmp), "replay")
        service = Services(port, store, Policy(20, False, False, 0, False, True, True), {})
        service.clear(full).require(count=2129, display_total=2129)
        assert not steps and store.read().bag_lock is None and store.read().pending is None
        port.reset_visit()
        store = StateStore(Path(tmp), "settlement")
        service = Services(port, store, Policy(20, False, False, 0, True, False, False), {})
        for key in ("m89", "r10", "m113", "m125"):
            use(key)
            try:
                service.settle(port.read(), "unowned")
            except Takeover as exc:
                assert str(exc) == "UnownedResult"
            else:
                raise AssertionError("Unowned result accepted")
        use("m89")
        port.reset_visit()
        receipt = port.read()
        receipt.require(done=10, size=10, failed=0, sold=False)
        batch = Batch(
            "proof",
            "online",
            "settling",
            task="FarmEnergyDump",
            target=receipt.fields["target"],
            floor=receipt.fields["floor"],
            size=10,
            progress=10,
            wins=10,
            loot="rune",
            cost=9,
        )
        store.save(replace(store.read(), batch=batch))
        service = Services(port, store, Policy(20, False, False, 0, True, False, False), {})
        steps = change(
            ("m118", (1091, 617, 101, 37)), ("m123", (913, 616, 122, 46)), ("m125", (526, 434, 1, 1))
        )
        service.settle(receipt, "proof")[0].require(sold=True)
        assert not steps and store.read().batch.sale_done and not store.read().pending
    print(
        "P2 replay passed: 200 redacted frames, native OCR, two drags, opening, minimize, inventory, preset settlement and IV quotes"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    replay(parser.parse_args().root.resolve())
