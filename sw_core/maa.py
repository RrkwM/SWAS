"""Observe frames inside PipelineTask, including retry frames invisible to a Tasker job."""

from pathlib import Path

import numpy as np
from maa.controller import Controller, CustomController
from maa.define import LoggingLevelEnum
from maa.resource import Resource
from maa.tasker import Tasker

from sw_core.contracts import CaptureError, Evidence, Takeover, UnknownPage
from sw_core.resources import BUNDLE, INPUTS, PASSIVE, Manifest


class FrameBridge(CustomController):
    """Use Maa's short-side conversion on the real driver. Both sides use the same coordinates."""

    def __init__(self, driver: Controller, receive, invalidate):
        self.driver = driver
        self.receive = receive
        self.invalidate = invalidate
        self.frames = 0
        self.failed = False
        self.input_failed = False
        super().__init__()

    def connect(self):
        try:
            return self.driver.post_connection().wait().succeeded
        except Exception:
            return False

    def request_uuid(self):
        return "SWAS"

    def get_features(self):
        return 0

    def screencap(self):
        try:
            job = self.driver.post_screencap().wait()
            if job.succeeded and not self.failed:
                frame = job.get()
                if frame is not None and min(frame.shape[:2]) == 720 and frame.shape[2:] == (3,):
                    self.receive(frame)
                    self.frames += 1
                    return frame
        except Exception:
            # Never let Python exceptions escape through a native callback.
            pass
        self.failed = True
        self.invalidate()
        return np.empty((0, 0, 3), dtype=np.uint8)

    def _input(self, post, *args):
        if self.failed or self.input_failed:
            return False
        try:
            if post(*args).wait().succeeded:
                return True
        except Exception:
            pass
        self.input_failed = True
        return False

    def click(self, x, y):
        return self._input(self.driver.post_click, x, y)

    def swipe(self, x1, y1, x2, y2, duration):
        return self._input(self.driver.post_swipe, x1, y1, x2, y2, duration)

    # Unsupported inputs fail closed. No process control in the offline phase.
    def unsupported(self, *args):
        return False

    start_app = stop_app = input_text = click_key = key_down = key_up = unsupported
    touch_down = touch_move = touch_up = unsupported


class Runtime:
    def __init__(self, driver, receive, invalidate, bundle=None):
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        Tasker.set_log_dir(BUNDLE.parents[1] / "runtime/maa")
        Tasker.set_save_draw(False)
        Tasker.set_save_on_error(False)
        Tasker.set_debug_mode(False)
        self.resource = Resource()
        directory = Path(bundle or BUNDLE)
        if not self.resource.post_bundle(directory).wait().succeeded:
            raise Takeover("InvalidResource")
        try:
            nodes = set(self.resource.node_list)
            inputs = set()
            links = {}
            stops = set()
            for name in nodes:
                details = self.resource.get_node_data(name)
                if not details:
                    raise ValueError("Unavailable node")
                action = details["action"]["type"]
                links[name] = [step["name"] for step in details["next"]]
                if action == "StopTask":
                    # Maa v6 expands an omitted max_hit to UINT32_MAX.
                    if not details["enabled"] or details["max_hit"] != 2**32 - 1:
                        raise ValueError("Stop guard unavailable")
                    stops.add(name)
                if action in INPUTS:
                    inputs.add(name)
                elif action not in PASSIVE:
                    raise ValueError("Unreviewed action")
            self.manifest = Manifest.load(directory, nodes, inputs)
            self.manifest.validate_flow(links, stops)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise Takeover("InvalidManifest") from exc
        self.bridge = FrameBridge(driver, receive, invalidate)
        if not (
            driver.set_screenshot_target_short_side(720)
            and self.bridge.set_screenshot_target_short_side(720)
            and self.bridge.post_connection().wait().succeeded
        ):
            raise Takeover("ControllerUnavailable")
        self.tasker = Tasker()
        if not self.tasker.bind(self.resource, self.bridge) or not self.tasker.inited:
            raise Takeover("TaskerUnavailable")

    def capture(self):
        self.bridge.failed = False
        start = self.bridge.frames
        job = self.bridge.post_screencap().wait()
        if self.bridge.failed or not job.succeeded or self.bridge.frames == start:
            self.bridge.invalidate()
            raise CaptureError("NoFreshFrame")

    def run(self, entry: str, expected: set[str], *, handle_common_popups: bool = False) -> Evidence:
        # Internal actions cannot be submitted directly, bypassing preconditions.
        if entry not in self.manifest.public_entries or not expected:
            raise Takeover("InvalidEntry")
        self.bridge.failed = False
        start = self.bridge.frames
        if self.bridge.input_failed:
            raise Takeover("InputUnconfirmed")
        overrides = self.manifest.overrides(handle_common_popups)
        job = self.tasker.post_task(entry, overrides).wait()
        if self.bridge.input_failed:
            self.bridge.invalidate()
            raise Takeover("InputUnconfirmed")
        detail = job.get()
        frames = self.bridge.frames - start
        if self.bridge.failed:
            self.bridge.invalidate()
            raise CaptureError("LostFrame")
        nodes = detail.nodes if detail else []
        if any(n.action and str(n.action.action) == "StopTask" for n in nodes):
            raise Takeover("PipelineStopped")
        if (
            not job.succeeded
            or not nodes
            or not frames
            or any(not n.completed or not n.action or not n.action.success for n in nodes)
        ):
            raise UnknownPage("NoVerifiedTerminal")
        trace = Evidence(entry, tuple(n.name for n in nodes), frames)
        if trace.terminal not in expected:
            raise Takeover("UnexpectedTerminal")
        return trace
