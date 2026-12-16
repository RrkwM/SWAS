"""Alasio owns RGB caches. Maa owns the BGR controller and every native task."""

import hashlib
import json
import os
from functools import cached_property
from pathlib import Path

from alasio.device.base import DeviceBase
from alasio.device.config import DeviceConfig

from sw_core.contracts import CaptureError, Evidence, Takeover

ROOT = Path(__file__).resolve().parents[1]


def checked_ocr(root):
    folder = root / "toolkit/ocr"
    specs = json.loads((root / "portable.lock.json").read_bytes())["ocr"]
    for name, digest in specs["files"].items():
        file = folder / name
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise Takeover("MissingOrInvalidOCR")
    return folder


class MaaDevice(DeviceBase):
    def __init__(self, config: DeviceConfig, controller=None, *, bundle=None):
        super().__init__(config)
        self.driver = controller
        self._bound_serial = None
        self.handle_common_popups = False
        self.runtime = None
        if controller is not None:
            from sw_core.maa import Runtime

            self.runtime = Runtime(controller, self._receive, self._invalidate, bundle)

    @classmethod
    def from_adb(cls, config: DeviceConfig, adb_path, address: str):
        # No discovery or automatic fallback.
        if not adb_path or not address.strip() or address.strip().lower() == "auto":
            raise Takeover("ExplicitDeviceRequired")
        from maa.controller import AdbController

        return cls(config, AdbController(adb_path, address))

    def for_task(self, serial):
        """Only the holder of an admitted game visit may initialize a controller."""
        if self.runtime is not None and self._bound_serial is None:
            return self  # Controller supplied directly by the embedding host.
        serial = serial.strip()
        if (
            not serial
            or len(serial) > 255
            or not serial.isascii()
            or serial.lower() == "auto"
            or not (serial[0].isalnum() or serial[0] == "_")
            or any(not (ch.isalnum() or ch in "_.:-") for ch in serial)
        ):
            raise Takeover("ExplicitDeviceRequired")
        if self._bound_serial is not None:
            if self._bound_serial != serial:
                raise Takeover("DeviceChangedRestartWorker")
            return self
        path = Path(os.environ.get("SWAS_ADB_PATH") or ROOT / "platform-tools/adb.exe")
        if not path.is_absolute() or path.name.lower() != "adb.exe" or not path.is_file():
            raise Takeover("MissingPlatformTools")
        model = checked_ocr(ROOT)
        device = self.from_adb(self.config, path, serial)
        if not device.runtime.resource.post_ocr_model(model).wait().succeeded:
            raise Takeover("OCRLoadFailed")
        device._bound_serial = serial
        device.handle_common_popups = self.handle_common_popups
        return device

    def _receive(self, bgr):
        import cv2

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        self.set_image(rgb)
        self.screenshot_deque_append(rgb.copy())
        self.backend_send_preview()

    def _invalidate(self):
        super().on_idle()

    def on_task_switch(self):
        reset = getattr(self.__dict__.get("farm_port"), "reset_visit", None)
        if reset:
            reset()
        self.on_idle()
        self.screenshot_deque.clear()

    def on_idle(self):
        self._invalidate()
        if self.runtime:
            self.runtime.tasker.clear_cache()

    @property
    def manifest(self):
        if not self.runtime:
            raise Takeover("Disconnected")
        return self.runtime.manifest

    @cached_property
    def farm_port(self):
        from sw_core.battle import MaaBattlePort

        return MaaBattlePort(self)

    def screenshot(self):
        if not self.runtime:
            raise CaptureError("Disconnected")
        self.runtime.capture()
        return self.image

    def run(self, entry: str, expected: set[str]) -> Evidence:
        if not self.runtime:
            raise Takeover("Disconnected")
        return self.runtime.run(entry, expected, handle_common_popups=self.handle_common_popups)
