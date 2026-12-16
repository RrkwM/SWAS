"""Opt-in native P4 replay on a fixed historical cohort and a separate masked live pack."""

import argparse
import hashlib
import os
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import pytest

from sw_core import magic_view, tower_screen
from sw_core.contracts import Takeover
from sw_core.foreground import View
from sw_core.navigation import NavService
from tests.memory import MemoryController, device_for, scene
from tools.index_screenshots import classify, filenames

COHORT = "0c31a3554307128d242c1fb9ed19210f4e4ebf0e06c1a568d0693da0efd21abb"


def candidates(root):
    files = set(filenames(root))
    albums = defaultdict(list)
    for path in sorted(files, key=lambda p: p.as_posix().casefold()):
        label, phase = classify(path, files)
        if phase == "P4":
            albums[label].append(path)
    ordered = [albums[label] for label in sorted(albums)]
    joined = "\n".join(p.as_posix() for album in ordered for p in album)
    if hashlib.sha256(joined.encode()).hexdigest() != COHORT:
        raise ValueError("Re-audit P4 cohort before decoding")
    assert list(map(len, ordered)) == [13, 8, 105, 59, 72, 74]
    for group, album in enumerate(ordered):
        for ordinal, path in enumerate(album):
            source = (root / path).resolve()
            if not source.is_relative_to(root):
                raise ValueError("Untrusted cohort link")
            yield group, ordinal, source


def mask(group, ordinal, source):
    image = cv2.imdecode(np.frombuffer(source.read_bytes(), np.uint8), 1)
    if group == 1:
        assert image.shape == (720, 1558, 3)
    else:
        assert image.shape == (1080, 1920, 3)
        image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_AREA)
    # Retain only the public timer, active difficulty, challenge status and title bands.
    if group == 0 and ordinal < 7:
        regions = [(786, 95, 1001, 174)]
    elif group == 1:
        regions = [(778, 75, 988, 124)] if ordinal in {4, 5} else [(522, 143, 653, 211)]
    else:
        regions = [(470, 60, 828, 213), (1087, 94, 1244, 162)]
        if group in (0, 2):
            regions.append((166, 626, 300, 677))
    result = np.zeros_like(image)
    for x, y, end, bottom in regions:
        result[y:bottom, x:end] = image[y:bottom, x:end]
    return result


def historical(dev, root):
    driver = dev.driver
    assert isinstance(driver, MemoryController)
    totals = Counter()
    for group, ordinal, path in candidates(root):
        image = mask(group, ordinal, path)
        driver.frames.clear()
        driver.frames.append(image)
        frame = dev.runtime.observation()
        area = dev.manifest.activities
        view = View(area["tower"], frame, "")
        if group == 0 and ordinal < 7:
            shelf = View(area["magic"], frame, "")
            stamp = magic_view.countdown(shelf)
            if stamp:
                totals["timer"] += 1
                assert 0 <= int(stamp[0]) <= 8
            with pytest.raises(Takeover):
                magic_view.read(shelf, "guild")
        elif group == 1:
            # Old help cards and prompt text cannot prove entry into an active guild match.
            assert not frame.match([area["tower"].scenes["ready"]])[1]
            guild = area["guild"]
            assert not frame.match([guild.scenes["choice"], guild.scenes["board"], guild.scenes["closed"]])[1]
        elif group in (0, 2):
            if group == 2 and ordinal in {40, 41, 42, 92, 93}:
                with pytest.raises(Takeover, match="ForbiddenTower"):
                    tower_screen.mode(view)
                totals["blocked"] += 1
            elif view.has("normal") or view.has("hard"):
                totals[tower_screen.mode(view)] += 1
            else:
                with pytest.raises(Takeover):
                    tower_screen.mode(view)
        else:
            if view.has("running"):
                totals["running"] += 1
            if proof := view.match("result"):
                expected = "normal" if group == 5 else "hard"
                floor = int(proof[1])
                assert tower_screen.result(view, expected, floor) == floor
                with pytest.raises(Takeover):
                    tower_screen.result(view, expected, floor + 1)
                totals[expected + "_result"] += 1
        totals["frames"] += 1
        assert not driver.inputs
        if (ordinal + 1) % 50 == 0:
            print(f"P4 cohort checked: {totals['frames']}", flush=True)
    print("P4 historical:", dict(totals), flush=True)
    assert totals["frames"] == 331 and totals["blocked"] == 5
    # The frozen cohort has measured minimum positive coverage in each domain.
    coverage = dict(timer=5, normal=10, hard=7, running=83, normal_result=10, hard_result=14)
    for name, minimum in coverage.items():
        assert totals[name] >= minimum, (name, minimum, totals[name])


def device(root):
    dev = device_for()
    model = root / "assets/resource/model/ocr"
    assert dev.runtime.resource.post_ocr_model(model).wait().succeeded
    return dev


def promotions(dev, folder):
    """Both real promotions have different titles and share the safe controls."""
    for width in (1280, 1680):
        offset = (width - 1280) // 2
        for key in ("ad", "anniversary"):
            path = folder / "hub" / (key + ".png")
            original = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            assert original.shape == (720, 1280, 3)
            layer = np.pad(original, ((0, 0), (offset, offset), (0, 0)))
            for enabled in (False, True):
                dev.handle_common_popups = enabled
                dev.driver.frames.clear()
                dev.driver.inputs.clear()
                dev.driver.frames.extend([layer, scene("World", width=width)])
                if not enabled:
                    with pytest.raises(Takeover, match="PipelineStopped"):
                        NavService(dev).go("map")
                    assert not dev.driver.inputs
                    continue
                assert NavService(dev).go("map") == "map"
                [(x, y)] = dev.driver.inputs
                assert 1228 <= x - offset < 1264 and 67 <= y < 102
    print("P4 hub: 2 masked promotions, policy off/on at 1280/1680 passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--masked", type=Path, default=os.environ.get("SWAS_P4_REPLAY"))
    parser.add_argument("--luck", type=Path, default=os.environ.get("SWAS_LUCK_REPLAY"))
    args = parser.parse_args()
    root = args.root.resolve()
    historical(device(root), root)
    if args.masked is None:
        print("P4 masked live pack not requested")
        return
    from tests import exchange_replay, magic_replay, scout_replay, tower_replay

    folder = args.masked.resolve(strict=True)
    promotions(device(root), folder)
    for suite in (magic_replay, exchange_replay, tower_replay, scout_replay):
        adapter = device(root)
        result = suite.replay(adapter, folder)
        if suite is scout_replay and args.luck:
            suite.read_luck(adapter, args.luck.resolve(strict=True), folder)
            print("P4 luck: positive and zero on both layouts passed", flush=True)
        extra = f", {result} samples" if result is not None else ""
        print(f"P4 {suite.__name__} 1280/1680 passed{extra}, {adapter.driver.count} captures", flush=True)


if __name__ == "__main__":
    main()
