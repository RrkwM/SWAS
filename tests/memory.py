"""Deterministic BGR input. No ADB discovery or system input."""

from collections import deque

import cv2
import numpy as np
from alasio.device.config import DeviceConfig
from maa.controller import CustomController

from module.device import MaaDevice
from sw_core.resources import BUNDLE
from sw_core.state import Batch


def active_ticket(now, ticket="ticket", *, pool="normal", size=10, cost=8, progress=1):
    """Explicit simulated client-side repeat. These fields are normally written by Commission."""
    stamp = int(now.timestamp())
    return Batch(
        ticket,
        "online",
        "running",
        task="Background",
        target="Giant" if pool == "normal" else "Dimension",
        floor="highest",
        pool=pool,
        loot="rune",
        size=size,
        cost=cost,
        progress=progress,
        started=stamp - 30,
        observed_at=stamp - 20,
        due=stamp + 480,
        pre_energy=400,
        pre_capacity=120,
        minimized=True,
    )


class MemoryController(CustomController):
    def __init__(self, *frames):
        self.frames = deque(frames)
        self.count = 0
        self.inputs = []
        super().__init__()

    def connect(self):
        return True

    def request_uuid(self):
        return "memory"

    def get_features(self):
        return 0

    def screencap(self):
        self.count += 1
        return self.frames.popleft() if len(self.frames) > 1 else self.frames[0]

    def click(self, x, y):
        self.inputs.append((x, y))
        return True

    def unexpected(self, *args):
        self.inputs.append(("unexpected", *args))
        return False

    swipe = start_app = stop_app = input_text = click_key = key_down = key_up = unexpected
    touch_down = touch_move = touch_up = unexpected


def device_for(*frames, bundle=None, handle_common_popups=True):
    config = DeviceConfig()
    config.config_name = "Memory"
    object.__setattr__(config, "Error_ScreenshotLength", 12)
    dev = MaaDevice(config, MemoryController(*frames), bundle=bundle)
    dev.handle_common_popups = handle_common_popups
    return dev


def scene(*keys, width=1280):
    """Synthetic board populated with reviewed public patches only."""
    image = np.zeros((720, width, 3), np.uint8)
    layout = {
        "Island": [("battle", 688, 628), ("tasks", 939, 645), ("gate_middle", 589, 245)],
        "World": [("world", 1180, 7), ("btn_back", 1186, 638)],
        "Gate": [("move", 798, 641), ("repeat", 548, 641)],
        "Destinations": [("destinations", 936, 38), ("btn_close_x", 1207, 40)],
        "Offer": [("offer", 188, 62), ("close_offer", 1222, 66)],
        "Platform": [("platform", 522, 86), ("cancel", 151, 82)],
        "Web": [("web", 195, 650), ("web_close", 1103, 638)],
        "Notice": [("notice", 605, 88), ("notice_close", 1005, 101)],
        "OfferAlt": [("offer_alt", 399, 61), ("close_alt", 1230, 68)],
        "Pending": [("pending", 423, 260)],
        "Title": [("start", 559, 585)],
        "Loading": [("loading", 510, 587)],
        "Info": [("info", 584, 100)],
    }
    for key in keys:
        for file, x, y in layout[key]:
            # Hub patches live directly in each language root. Domains may reuse
            # a basename without changing any of the public navigation fixtures.
            [asset] = (BUNDLE / "image").glob(f"*/{file}.png")
            crop = cv2.imdecode(np.frombuffer(asset.read_bytes(), np.uint8), 1)
            # Relocate whole panels, keeping the patch pixels unchanged.
            delta = width - 1280
            if key in {"Island", "World", "Gate", "Destinations"} and file != "gate_middle":
                x += round(delta * 0.74)
            else:
                x += delta // 2
            h, w = crop.shape[:2]
            image[y : y + h, x : x + w] = crop
    return image
