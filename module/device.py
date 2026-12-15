"""Alasio owns RGB caches. Maa owns the BGR controller and every native task."""

from functools import cached_property

from alasio.device.base import DeviceBase
from alasio.device.config import DeviceConfig

from sw_core.contracts import CaptureError, Evidence, Takeover


class MaaDevice(DeviceBase):
    def __init__(self, config: DeviceConfig, controller=None, *, bundle=None):
        super().__init__(config)
        self.driver = controller
        self.handle_common_popups = False
        self.runtime = None
        if controller is not None:
            from sw_core.maa import Runtime

            self.runtime = Runtime(controller, self._receive, self._invalidate, bundle)

    @classmethod
    def from_adb(cls, config: DeviceConfig, adb_path, address: str):
        # No discovery, no automatic fallback. The offline scheduler never calls this factory.
        if not adb_path or not address.strip() or address.strip().lower() == "auto":
            raise Takeover("ExplicitDeviceRequired")
        from maa.controller import AdbController

        return cls(config, AdbController(adb_path, address))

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
