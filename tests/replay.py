"""Opt-in offline replay. A fixed P1 filename cohort, no original frames in Maa or output."""

import argparse
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

from sw_core.contracts import Takeover
from sw_core.navigation import NavService
from tests.memory import device_for
from tools.index_screenshots import classify, filenames

COHORT = "202e8a1ad800aab22049f207b3ff183358ea88b6f777c8f5922d2b68e07879dd"


def candidates(root):
    files = set(filenames(root))
    albums = defaultdict(list)
    for path in sorted(files, key=lambda p: p.as_posix().casefold()):
        alias, phase = classify(path, files)
        if phase == "P1":
            albums[alias[0]].append(path)
    joined = "\n".join(p.as_posix() for k in sorted(albums) for p in albums[k])
    if hashlib.sha256(joined.encode()).hexdigest() != COHORT:
        raise ValueError("P1 cohort changed. Re-audit before decoding.")
    return {f"{k}{i}": root / p for k, paths in albums.items() for i, p in enumerate(paths)}


def labels():
    result = {}

    def add(page, **groups):
        for key, indices in groups.items():
            for i in indices:
                code = key + str(i)
                assert code not in result
                result[code] = page

    add("World", m=[9, 62, 63, 64], c=[25, 48, 51, 52], d=[14, 15], t=[4, 5])
    add("Gate", m=[26, 27, 40, 114], c=[24], d=[7], l=[4], t=[1, 9])
    add(
        "Destinations",
        m=[*range(28, 37), *range(42, 51), 100],
        c=[0, 4, 5, 6],
        d=range(8, 12),
        p=[4],
        t=[2, 3],
    )
    add(
        "Island",
        m=[
            *range(2, 9),
            *range(10, 26),
            *range(37, 40),
            41,
            *range(51, 54),
            55,
            56,
            *range(58, 62),
            *range(65, 80),
            *range(81, 100),
            102,
            103,
            105,
            109,
            110,
            112,
            *range(115, 130),
            132,
            133,
        ],
        c=[1, 2, 3, 9, 14, 15, 19, 23],
        d=[1, 2, 3, 6, 16, 17, 18, 21],
        p=[5, 7],
        t=[0, 7, 8],
    )
    add("Title", m=[0], p=[1, 10])
    add("Loading", p=[0])
    add("Platform", l=[6], p=[8])
    add("Offer", m=[107, 111, 131], c=[7], l=[1, 5], t=[6])
    add("Notice", m=[80])
    add("Web", m=[1])
    return result


def redacted(paths, key):
    if key == "m106":
        raise ValueError("Excluded")
    src = cv2.imdecode(np.frombuffer(paths[key].read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if src is not None and src.shape[:2] == (1080, 1920):
        src = cv2.resize(src, (1280, 720), interpolation=cv2.INTER_AREA)
    if src is None or src.shape[:2] != (720, 1558 if key.startswith("d") else 1280):
        raise ValueError("Re-audit crop layout")
    out = np.zeros_like(src)
    w = src.shape[1]
    # Compare the same strips on negatives, including dimmed menus under modal dialogs.
    rectangles = [
        (w - 855, 624, w, 714),
        (w - 437, 36, w - 9, 86),
        (455, 572, 871, 643),
        (575, 95, 735, 136),
        (388, 240, 902, 312),
    ]
    if key.startswith(("c", "d", "t")) or key in {"m9", "m62", "m63", "m64"}:
        rectangles.append((w - 185, 6, w - 8, 39))
    if key.startswith("d"):
        rectangles.append((1377, 535, 1445, 573))
    if key in {"p8", "l6", "c10", "c11", "c12", "c13"}:
        rectangles.extend([(151, 82, 212, 120), (522, 86, 761, 130)])
    if key in {"c7", "l1", "l5", "t6", "m107", "m111", "m131"}:
        rectangles.extend([(187, 58, 769, 115), (1222, 66, 1264, 105)])
    if key == "m80":
        rectangles.extend([(605, 88, 675, 126), (1005, 101, 1044, 143)])
    if key == "m1":
        rectangles.extend([(195, 650, 375, 688), (1103, 638, 1157, 692)])
    if key == "t0":
        rectangles.append((589, 245, 695, 391))
    if key == "d6":
        rectangles.append((722, 231, 767, 269))
    for x, y, right, bottom in rectangles:
        out[y:bottom, x:right] = src[y:bottom, x:right]
    return out


def replay(root):
    paths = candidates(root)
    expected = labels()
    assert len(paths) == 239 and set(expected) <= paths.keys()
    dev = device_for()
    counts = Counter()
    misses = []
    for code in paths:
        if code == "m106":
            continue
        dev.driver.frames.clear()
        dev.driver.frames.append(redacted(paths, code))
        try:
            actual = dev.run("Inspect", set(expected.values())).terminal
        except Takeover as exc:
            if str(exc) != "PipelineStopped":
                raise
            actual = "Rejected"
        counts[actual] += 1
        if actual != expected.get(code, "Rejected"):
            misses.append((code, expected.get(code, "Rejected"), actual))
    assert not dev.driver.inputs
    print("P1 cohort=239 excluded=1", dict(counts), flush=True)
    if misses:
        raise AssertionError(misses)

    def sequence(*keys):
        dev.driver.frames.clear()
        dev.driver.inputs.clear()
        dev.driver.frames.extend(redacted(paths, k) for k in keys)

    def hits(*rectangles):
        for (x, y), (left, top, w, h) in zip(dev.driver.inputs, rectangles, strict=True):
            assert left <= x < left + w and top <= y < top + h, (x, y, left, top, w, h)

    for island, gate, listing, back in [("t0", "t1", "t2", "t7"), ("d6", "d7", "d8", "d21")]:
        sequence(island, island, island, gate, gate, listing)
        assert NavService(dev).go("routes") == "routes"
        wide = island == "d6"
        hits((722, 231, 45, 38) if wide else (589, 245, 106, 146), (798 + 204 * wide, 641, 93, 59))
        sequence(listing, listing, back, back)
        assert NavService(dev).go("home") == "home" and len(dev.driver.inputs) == 1
        hits((1206 + 207 * wide, 35, 50, 50))
    sequence("t0", "c7", "t7", "t7")
    proof = dev.run("Locate", {"Island"})
    assert "IslandAfterOffer" in proof.nodes and len(dev.driver.inputs) == 1
    hits((1222, 66, 42, 39))
    sequence("p8", "l6")
    try:
        dev.run("Locate", {"Island"})
    except Takeover as exc:
        assert str(exc) == "PipelineStopped"
    else:
        raise AssertionError("Repeated platform overlay did not stop")
    hits((151, 82, 61, 38))
    sequence("p1", "p0", "t0", "t0")
    assert dev.run("Locate", {"Island"}).terminal == "Island" and len(dev.driver.inputs) == 1
    hits((559, 585, 160, 49))
    print("P1 replay passed: 238 redacted frames and 7 scripted sequences")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    replay(parser.parse_args().root)
