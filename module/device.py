"""Alasio owns RGB caches. Maa owns the BGR controller and every native task."""

import hashlib
import json
import os
from contextlib import nullcontext
from functools import cached_property
from pathlib import Path

from alasio.device.base import DeviceBase
from alasio.device.config import DeviceConfig
from alasio.logger import logger

from sw_core.contracts import CaptureError, Evidence, Takeover

ROOT = Path(__file__).resolve().parents[1]


def device_help(field):
    text = Path(__file__).parent / "config/general/general_i18n.json"
    logger.warning(json.loads(text.read_bytes())["GameDevice"][field]["zh-CN"]["help"])


def _address(serial):
    if (
        not serial
        or len(serial) > 255
        or not serial.isascii()
        or serial.lower() == "auto"
        or not (serial[0].isalnum() or serial[0] == "_")
        or any(not (ch.isalnum() or ch in "_.:-") for ch in serial)
    ):
        device_help("Serial")
        raise Takeover("ExplicitDeviceRequired")
    return serial


def _adb_path(configured):
    from tools import platform_tools

    explicit = configured.strip() or os.environ.get("SWAS_ADB_PATH", "").strip()
    if explicit:
        path = Path(explicit)
        if path.name.lower() != "adb.exe" or not platform_tools.usable(ROOT, path):
            device_help("AdbPath")
            raise Takeover("InvalidAdbPath")
        return path
    return platform_tools.local(ROOT)


def _resolve_target(serial, adb_path):
    from tools import platform_tools

    serial = serial.strip()
    auto = not serial or serial.lower() == "auto"
    if not auto:
        _address(serial)
    path = _adb_path(adb_path)
    if path and not auto:
        return path, serial, None

    from maa.toolkit import Toolkit

    try:
        devices = Toolkit.find_adb_devices(specified_adb=path) if path else Toolkit.find_adb_devices()
        if not devices and path is None:
            path = platform_tools.emulator(ROOT)
            if path and auto:
                devices = Toolkit.find_adb_devices(specified_adb=path)
    except (OSError, RuntimeError, ValueError) as exc:
        device_help("AdbPath")
        raise Takeover("AdbDiscoveryFailed") from exc
    discovered = None
    if auto:
        if len(devices) != 1:
            device_help("Serial")
            if not devices and path is None:
                device_help("AdbPath")
            for item in devices:
                logger.warning(f"{item.name}  {item.address}")
            raise Takeover("MultipleAdbDevices" if devices else "NoAdbDevice")
        discovered = devices[0]
        serial = _address(discovered.address.strip())
    if path is None:
        # Prefer the chosen emulator's own binary. Never replace a manual address.
        for item in sorted(devices, key=lambda d: d.address != serial):
            candidate = Path(item.adb_path)
            if platform_tools.usable(ROOT, candidate):
                return candidate, serial, discovered
        device_help("AdbPath")
        raise Takeover("MissingPlatformTools")
    return path, serial, discovered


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
        self._bound_adb_path = None
        self.handle_common_popups = False
        self.runtime = None
        if controller is not None:
            from sw_core.maa import Runtime

            self.runtime = Runtime(controller, self._receive, self._invalidate, bundle)

    @classmethod
    def from_adb(cls, config: DeviceConfig, adb_path, address: str, *, discovered=None):
        # The direct entry always requires a concrete target, including on test hardware.
        if not adb_path:
            raise Takeover("ExplicitDeviceRequired")
        from maa.controller import AdbController

        options = {}
        if discovered is not None:
            options = dict(
                screencap_methods=discovered.screencap_methods,
                input_methods=discovered.input_methods,
                config=discovered.config,
            )
        return cls(config, AdbController(adb_path, _address(address.strip()), **options))

    def for_task(self, serial, adb_path="", *, bind=None):
        """Only the holder of an admitted game visit may initialize a controller."""
        if self.runtime is not None and self._bound_serial is None:
            return self  # Controller supplied directly by the embedding host.
        path, serial, discovered = _resolve_target(serial, adb_path)
        resolved_path = path.resolve()
        if self._bound_serial == serial:
            if self._bound_adb_path != resolved_path:
                raise Takeover("AdbPathChangedRestartWorker")
            return self
        with bind(serial) if bind else nullcontext():
            if self._bound_serial is not None:
                raise Takeover("DeviceChangedRestartWorker")
            model = checked_ocr(ROOT)
            device = self.from_adb(self.config, path, serial, discovered=discovered)
            if not device.runtime.resource.post_ocr_model(model).wait().succeeded:
                raise Takeover("OCRLoadFailed")
            device._bound_serial = serial
            device._bound_adb_path = resolved_path
            device.handle_common_popups = self.handle_common_popups
            logger.info(f"Connected ADB device: {serial} ({resolved_path})")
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
