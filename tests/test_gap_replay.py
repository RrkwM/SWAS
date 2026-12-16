"""Opt-in masked map-to-map replay. No device, exported images or production state."""

import argparse
from pathlib import Path

import cv2
import numpy as np
import pytest

from sw_core.battle import MaaBattlePort
from sw_core.contracts import Screen, Takeover
from sw_core.foreground import View
from sw_core.gap import SingleRun
from tests.memory import device_for


def _board(root, key, width):
    frame = cv2.imdecode(np.frombuffer((root / (key + ".png")).read_bytes(), np.uint8), 1)
    assert frame.shape == (720, 1280, 3)
    if width == 1280:
        return frame
    board = np.zeros((720, width, 3), np.uint8)
    right = width - 1280
    center = right // 2

    def move(x, y, w, h, shift):
        board[y : y + h, x + shift : x + w + shift] = frame[y : y + h, x : x + w]

    if key == "gapinitial":
        move(220, 310, 660, 387, center)
        move(1130, 0, 150, 720, right)
    elif key == "gchapter":
        move(595, 0, 685, 720, right)
    elif key.endswith("ready"):
        move(386, 0, 516, 80, center)
        move(958, 401, 322, 319, right)
    elif key.endswith("started"):
        move(0, 550, 326, 170, 0)
    elif key in ("gexit", "wexit2"):
        move(50, 68, 1180, 414, center)
        move(661, 520, 619, 200, right)
    else:
        move(0, 0, 1280, 720, center)
    return board


def _route(story, width):
    # Input points for each transition. Empty coordinates mark automatic combat.
    right = width - 1280
    center = right // 2
    if story:
        return [
            ("gapinitial", (325 + center, 392)),
            ("gchapter", (1180 + right, 276)),
            ("gready", (1113 + right, 529)),
            ("gstarted", ()),
            ("gwon2", (640 + center, 116)),
            ("gloot2", (633 + center, 418)),
            ("gopened", (891 + center, 194)),
            ("gexit", (903 + right, 590)),
            ("gchapter", (1238 + right, 62)),
        ]
    return [
        ("gapinitial", (715 + center, 661)),
        ("wareas", (380 + center, 605, 380 + center, 357)),
        ("wareas2", (381 + center, 630, 381 + center, 382)),
        ("wareas3", (381 + center, 637)),
        ("wtower", (739 + center, 600, 739 + center, 355)),
        ("wend0", (739 + center, 600, 739 + center, 355)),
        ("wend1", (1064 + center, 637)),
        ("wready", (1113 + right, 529)),
        ("wstarted", ()),
        ("wwon2", (640 + center, 116)),
        ("wbox", (633 + center, 418)),
        ("wopened", (640 + center, 638)),
        ("wexit", (639 + center, 553)),
        ("wexit2", (903 + right, 590)),
        ("wreturned", (1149 + center, 67)),
    ]


def _run(root, dev, target, width):
    story = target == "GarenOutskirts"
    route = _route(story, width)
    images = {key: _board(root, key, width) for key, _ in route}
    port = MaaBattlePort(dev)
    single = SingleRun(port)
    driver = dev.driver

    def display(image):
        driver.frames.clear()
        driver.frames.append(image)

    def advance(*event):
        if not route:
            return False
        key, expected = route[0]
        if len(event) != (5 if len(expected) == 4 else len(expected)):
            return False
        # The map recognizer sometimes includes the skull left of the name.
        tolerance = 18 if key == "gapinitial" else 10
        if any(abs(a - b) > tolerance for a, b in zip(event, expected)):
            return False
        route.pop(0)
        display(images[route[0][0] if route else "gapinitial"])
        return True

    # The masked cohort starts on the map after the repeat panel was closed.
    def leave(name, source):
        assert name == "leave_panel" and source.kind == "panel"
        return Screen("idle", {})

    wait = single.panel.wait

    def outcome(name):
        assert advance()
        return wait(name)

    port._step = leave
    single.panel.wait = outcome
    driver.click = driver.swipe = advance
    display(images["gapinitial"])
    ready = single.prepare(Screen("panel", dict(pool="normal")), target)
    ready.require(target=target, size=1, price=3 if story else 6, cleared=True, highest=True)
    result = single.act("start_single", ready, admit=lambda: True)
    result.require(won=True, done=1, floor=ready.fields["floor"])
    assert single.act("close_single", result, admit=lambda: True).kind == "idle" and not route

    def read(image, scene):
        display(image)
        return View(single.panel.spec, dev.runtime.observation(), scene)

    for x, y, w, h in (
        [(680, 329, 270, 47), (1126, 341, 109, 96), (1180, 347, 35, 43)]
        if story
        else [(475, 591, 43, 79), (666, 622, 99, 37), (1062, 578, 37, 37)]
    ):
        image = images["gchapter" if story else "wend1"].copy()
        left = x + (width - 1280) // (1 if story else 2)
        image[y : y + h, left : left + w] = 0
        with pytest.raises(Takeover):
            single._quote(read(image, "chapter" if story else "tower"))
    other = _board(root, "wwon2" if story else "gwon2", width)
    assert not single._won(read(other, "win"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    dev = device_for()
    assert dev.runtime.resource.post_ocr_model(args.model).wait().succeeded
    for width in (1280, 1680):
        for target in ("GarenOutskirts", "Water"):
            _run(args.frames, dev, target, width)
            print("Masked single map replay passed", width, target, flush=True)


if __name__ == "__main__":
    main()
