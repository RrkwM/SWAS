"""Observe frames inside PipelineTask, including retry frames invisible to a Tasker job."""

from pathlib import Path

import numpy as np
from maa.controller import Controller, CustomController
from maa.custom_recognition import CustomRecognition
from maa.define import LoggingLevelEnum
from maa.pipeline import JOCR, JColorMatch, JOr
from maa.resource import Resource
from maa.tasker import Tasker

from sw_core.contracts import CaptureError, Evidence, Takeover, UnknownPage
from sw_core.resources import BUNDLE, INPUTS, PASSIVE, Manifest, node_domains


class FrameBridge(CustomController):
    """Use Maa's short-side conversion on the real driver. Both sides use the same coordinates."""

    def __init__(self, driver: Controller, receive, invalidate):
        self.driver = driver
        self.receive = receive
        self.invalidate = invalidate
        self.frames = 0
        self.inputs = 0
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
                self.inputs += 1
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


class ObservationGuard(CustomRecognition):
    """Last member of an input's And recognition. Re-read the very frame being acted on."""

    check = None
    verified = False

    def analyze(self, context, argv):
        check, self.check = self.check, None
        try:
            if check and check(Recognition(argv.image, context.run_recognition_direct)):
                self.verified = True
                return [0, 0, 1, 1]
        except Exception:
            pass
        return None


class Recognition:
    """Execute named recognizers or constrained OCR against one immutable BGR capture."""

    def __init__(self, image, recognize):
        self.image = image
        self.recognize = recognize
        self.width = image.shape[1]

    def match(self, names):
        hit = self.recognize("Or", JOr(any_of=list(names)), self.image)
        if hit and hit.hit:
            result = hit.raw_detail[-1]
            return result["name"], result["box"]
        return None, None

    def boxes(self, name):
        hit = self.recognize("Or", JOr(any_of=[name]), self.image)
        if not hit or not hit.hit:
            return []
        items = hit.raw_detail[0]["detail"]["filtered"]
        return [item["box"] for item in items]

    def covers(self, area):
        for left, y, w, h in area.regions:
            x = self.width // 2 + left
            if x < 0 or x + w > self.width or y < 0 or y + h > self.image.shape[0]:
                return False
            params = JColorMatch(
                roi=[x, y, w, h],
                lower=[list(area.lower)],
                upper=[list(area.upper)],
                count=max(1, int(w * h * area.coverage)),
                connected=False,
            )
            result = self.recognize("ColorMatch", params, self.image)
            if not result or not result.hit:
                return False
        return True

    def _ocr(self, field, box):
        x, y, w, h = field.roi
        x += box[0] if box else ({"left": 0, "right": self.width, "center": self.width // 2}[field.origin])
        y += box[1] if box else 0
        if x < 0 or y < 0 or x + w > self.width or y + h > self.image.shape[0]:
            raise Takeover("OutsideCapture")
        params = JOCR(roi=[x, y, w, h], only_rec=field.only_rec, threshold=field.threshold)
        return self.recognize("OCR", params, self.image)

    def items(self, field, box):
        """Keep line geometry for row association, including labels with no counter."""
        result = self._ocr(field, box)
        if result is None or not result.hit:
            # A filtered token is evidence of unreadable text, not of an empty label.
            if field.require_all and (result is None or result.all_results or result.filtered_results):
                raise Takeover("PartialField")
            return []
        matches = [
            (match, tuple(token.box))
            for token in result.filtered_results
            if (match := field.parse(token.text))
        ]
        if field.require_all and len(matches) != len(result.all_results):
            raise Takeover("PartialField")
        return matches

    def text(self, field, box):
        result = self._ocr(field, box)
        if result and result.hit:
            vertical = field.axis == "vertical"
            tokens = sorted(result.filtered_results, key=lambda it: it.box[int(vertical)])
            if field.only_rec and len(tokens) != 1:
                return None
            if len(tokens) != len(result.all_results):
                return None
            if vertical:
                if len(tokens) < 2:
                    return None
                return field.parse("|".join(it.text for it in tokens))
            return field.parse(" ".join(it.text for it in tokens))
        return None


class Runtime:
    def __init__(self, driver, receive, invalidate, bundle=None):
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        Tasker.set_log_dir(BUNDLE.parents[1] / "runtime/maa")
        Tasker.set_save_draw(False)
        Tasker.set_save_on_error(False)
        Tasker.set_debug_mode(False)
        self.resource = Resource()
        self.guard = ObservationGuard()
        if not self.resource.register_custom_recognition("VerifyObservation", self.guard):
            raise Takeover("MissingGuard")
        directory = Path(bundle or BUNDLE)
        if not self.resource.post_bundle(directory).wait().succeeded:
            raise Takeover("InvalidResource")
        try:
            nodes = set(self.resource.node_list)
            inputs = set()
            links = {}
            stops = set()
            recognizers = {}
            for name in nodes:
                details = self.resource.get_node_data(name)
                if not details:
                    raise ValueError("Unavailable node")
                action = details["action"]["type"]
                recognizers[name] = details["recognition"]["param"]
                links[name] = [step["name"] for step in details["next"]]
                if action == "StopTask":
                    # Maa v6 expands an omitted max_hit to UINT32_MAX.
                    if not details["enabled"] or details["max_hit"] != 2**32 - 1 or details["inverse"]:
                        raise ValueError("Stop guard unavailable")
                    stops.add(name)
                if action in INPUTS:
                    inputs.add(name)
                elif action not in PASSIVE:
                    raise ValueError("Unreviewed action")
            self.manifest = Manifest.load(directory, nodes, inputs)
            self.manifest.validate_flow(links, stops)
            self.manifest.validate_domains(node_domains(directory), links, recognizers)
            self.overlay_rules = self.manifest.overlay_rules(recognizers)
            spec = self.manifest.battle
            rules = spec.region_rules()
            if rules and not self.resource.override_pipeline(rules):
                raise ValueError("Invalid regional OCR")
            tails = {cmd.confirmation.input for _, cmd in self.manifest.bindings() if cmd.confirmation}
            for name, control, scene, offset in self.manifest.guarded_inputs(links):
                act = self.resource.get_node_data(name)
                reco = act["recognition"]
                args = reco["param"]
                params = act["action"]["param"]
                if (offset or name in tails) and act["action"]["type"] != "Click":
                    raise ValueError("Unexpected offset")
                if params.get("target", True) is not True or tuple(params.get("target_offset", [0] * 4)) != (
                    offset or (0, 0, 0, 0)
                ):
                    raise ValueError("Misplaced input")
                if (
                    reco["type"] != "And"
                    or args["box_index"] != 0
                    or args["all_of"] != [control, scene, spec.guard]
                    or act["max_hit"] != 1
                    or act["repeat"] != 1
                    or act["inverse"]
                ):
                    raise ValueError("Unsafe task action")
            guard = self.resource.get_node_data(spec.guard)
            gate = guard["recognition"]
            if (
                gate["type"] != "Custom"
                or gate["param"]["custom_recognition"] != "VerifyObservation"
                or guard["inverse"]
                or not guard["enabled"]
            ):
                raise ValueError("Missing fresh observation")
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

    def observation(self):
        self.capture()

        def recognize(kind, params, image):
            job = self.tasker.post_recognition(kind, params, image).wait()
            task = job.get()
            if not task or not task.nodes:
                raise Takeover("ReadFailed")
            return task.nodes[0].recognition

        return Recognition(self.bridge.cached_image, recognize)

    def checked(self, transition, check, *, restrict=None, confirm=None):
        spec = next((spec for spec, cmd in self.manifest.bindings() if cmd == transition), None)
        if spec is None:
            raise Takeover("UnboundTransition")
        if bool(transition.confirmation) != callable(confirm):
            raise Takeover("MissingConfirmationPermit")
        if restrict is not None:
            if (
                not isinstance(restrict, (tuple, list))
                or len(restrict) != 4
                or any(type(n) is not int for n in restrict)
            ):
                raise Takeover("UnverifiedAnchor")
            x, y, w, h = restrict
            if min(x, y) < 0 or min(w, h) <= 0:
                raise Takeover("UnverifiedAnchor")
            restrict = tuple(restrict)

        def bounded(frame):
            if restrict is not None:
                dx, dy, _, _ = transition.offset or (0, 0, 0, 0)
                if not (
                    0 <= x + min(0, dx)
                    and x + w + max(0, dx) <= frame.width
                    and 0 <= y + min(0, dy)
                    and y + h + max(0, dy) <= frame.image.shape[0]
                ):
                    return False
            if not check(frame):
                return False
            if confirm:
                # Same job only. The first check has already been consumed.
                # A retry, a new visit or the initiating frame cannot reuse it.
                at, inputs = self.bridge.frames, self.bridge.inputs
                self.guard.check = lambda fresh: (
                    self.bridge.frames > at and self.bridge.inputs == inputs + 1 and confirm(fresh)
                )
            return True

        self.guard.verified = False
        self.guard.check = bounded
        try:
            proof = self.run(
                transition.entry,
                {spec.scenes[t] for t in transition.targets},
                restrict=restrict,
            )
            if not self.guard.verified:
                raise Takeover("NoInputProof")
            return proof
        finally:
            self.guard.check = None

    def run(
        self, entry: str, expected: set[str], *, handle_common_popups: bool = False, restrict=None
    ) -> Evidence:
        # Internal actions cannot be submitted directly, bypassing preconditions.
        if entry not in self.manifest.public_entries or not expected:
            raise Takeover("InvalidEntry")
        if self.manifest.public_entries[entry].role == "task" and not self.guard.check:
            raise Takeover("MissingInputPermit")
        self.bridge.failed = False
        start = self.bridge.frames
        if self.bridge.input_failed:
            raise Takeover("InputUnconfirmed")
        overrides = self.manifest.overrides(handle_common_popups)
        overrides.update(self.overlay_rules.get(entry, {}))
        if restrict is not None:
            transitions = (cmd for _, cmd in self.manifest.bindings())
            step = next((cmd for cmd in transitions if cmd.entry == entry), None)
            if (
                not step
                or not self.guard.check
                or len(restrict) != 4
                or min(restrict) < 0
                or not all(restrict[2:])
            ):
                raise Takeover("UnverifiedAnchor")
            overrides[step.control] = {"roi": list(restrict)}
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
