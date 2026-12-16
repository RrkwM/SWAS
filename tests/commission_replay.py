"""Optional two-batch replay of masked live evidence with a real Maa tasker and file ledger."""

import argparse
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
import pytest

from sw_core.commission import Commission
from sw_core.contracts import Policy, Takeover
from sw_core.planning import Plan
from sw_core.state import StateStore
from tests.memory import device_for, scene


def _frame(folder, role, width):
    if role == "gate":
        return scene("Gate", width=width)
    source = cv2.imdecode(np.frombuffer((folder / f"{role}.png").read_bytes(), np.uint8), 1)
    assert source.shape == (720, 1280, 3)
    if width == 1280:
        return source
    delta = width - 1280
    if role == "formation":
        # Header stays centered. End, size and payment controls follow the right edge.
        image = np.zeros((720, width, 3), np.uint8)
        image[:75, 400 + delta // 2 : 900 + delta // 2] = source[:75, 400:900]
        image[:, 940 + delta :] = source[:, 940:]
        return image
    return np.pad(source, ((0, 0), (delta // 2, delta // 2), (0, 0)))


def _play(dev, folder, width, work, mode, start_luck):
    plan = Plan("Replay", "Giant", mode, stop="rounds", limit=2)
    policy = Policy(20, False, False, 0, False, False, False)
    driver = dev.driver
    now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    tickets = set()
    previous_luck = start_luck
    for number in (1, 2):
        # Frame changes reflect only accepted controller events. No mocked reads, permits or bills.
        path = folder / str(number)
        steps = [
            ("reopen", "panel"),
            ("browse", "entered"),
            ("probe_bottom", "scrolled"),
            ("probe_bottom", "bottom"),
            ("fight", "formation"),
            ("start", "start"),
            ("minimize", "gate"),
            ("reopen", "summary"),
            ("close_result", "prompt"),
            ("close_result", "gate"),
        ]
        events = deque()
        events_seen = []

        def display(role):
            driver.frames.clear()
            driver.frames.append(_frame(path, role, width))

        # Recognize the target of every input on its masked source before
        # dispatch. A controller callback must never post nested Maa jobs.
        source = "gate"
        for name, role in steps:
            display(source)
            command = dev.manifest.battle.commands[name]
            control = command.confirmation.control if source == "prompt" else command.control
            _, box = dev.runtime.observation().match([control])
            assert box
            events.append((name, role, box))
            source = role

        def handle(*args):
            if not events:
                return False
            name, role, (x, y, w, h) = events.popleft()
            if name == "probe_bottom":
                if len(args) != 5:
                    return False
                a, b, c, d, duration = args
                if not (
                    x + 176 <= a < x + w + 176
                    and x + 176 <= c < x + w + 176
                    and y <= b < y + h
                    and y - 370 <= d < y + h - 370
                    and duration > 0
                ):
                    return False
            elif len(args) != 2 or not (x <= args[0] < x + w and y <= args[1] < y + h):
                return False
            events_seen.append(args)
            display(role)
            return True

        driver.click = driver.swipe = handle
        display("gate")
        store = StateStore(work, f"test{width}")
        due = Commission(dev.farm_port, store, policy, {}).visit(plan, now)
        batch = store.read().batch
        assert batch and batch.minimized and batch.status == "running" and batch.progress == 1
        assert batch.ticket and batch.ticket not in tickets and batch.size == 10 and batch.cost == 9
        assert batch.pre_luck is not None
        if previous_luck is not None:
            assert batch.pre_luck == previous_luck
        if number == 2 and mode == "dump":
            assert batch.pre_luck == 0
        assert due > now and len(events_seen) == 7
        assert all(y > end and duration > 0 for _, y, _, end, duration in events_seen[2:4])
        tickets.add(batch.ticket)

        # Reconstruct the service and read the ticket from disk for the next visit.
        store = StateStore(work, f"test{width}")
        now = Commission(dev.farm_port, store, policy, {}).visit(plan, due)
        saved = store.read()
        assert not events and not saved.batch and not saved.pending and not saved.bag_lock
        assert saved.last_ticket == batch.ticket and saved.last_luck == max(0, batch.pre_luck - 90)
        previous_luck = saved.last_luck
        assert saved.totals[plan.task].wins == 10 * number
        assert saved.totals[plan.task].energy == 90 * number
        x, y = events_seen[-1]
        assert width // 2 - 150 < x < width // 2 - 75 and 402 < y < 467
        display("prompt")
        with pytest.raises(Takeover, match="PipelineStopped"):
            dev.run(dev.manifest.entry_for("observe"), set(dev.manifest.pages.values()))
        assert len(events_seen) == 10 and store.read() == saved

    # A third start is refused before navigation.
    display("gate")
    count = driver.count
    assert Commission(dev.farm_port, store, policy, {}).visit(plan, now).date() > now.date()
    assert driver.count == count and store.read() == saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--mode", choices=["lucky", "dump"], default="lucky")
    parser.add_argument("--start-luck", type=int, help="Require the observed first opening balance")
    args = parser.parse_args()
    dev = device_for()
    assert dev.runtime.resource.post_ocr_model(args.model).wait().succeeded
    with TemporaryDirectory() as work:
        for width in (1280, 1680):
            _play(dev, args.frames, width, Path(work), args.mode, args.start_luck)
            print("Two masked ten-run batches, retention and final limit passed", width, flush=True)


if __name__ == "__main__":
    main()
