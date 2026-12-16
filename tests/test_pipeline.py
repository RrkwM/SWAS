"""Native v6 jobs, a real Alasio image/event encoder and a controller backed by RAM."""

from itertools import product
from threading import Lock
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from jsonschema import ValidationError
from maa.controller import ControllerEventSink

from sw_core.contracts import CaptureError, Takeover, UnknownPage
from sw_core.navigation import NavService
from sw_core.resources import BUNDLE, Manifest
from tests.memory import device_for, scene
from tools.check_pipeline import check_node, validator, verify


def test_static_and_negative_cases():
    nodes = verify()
    spec = Manifest.load(
        BUNDLE, set(nodes), {k for k, n in nodes.items() if n.get("action") in {"Click", "Swipe"}}
    )
    checker = validator()
    for bad in [{"action": "Nonexistent"}, {"timeout": "-1"}, {"next": 5}]:
        with pytest.raises(ValidationError):
            checker.validate({"Invalid": bad})
    for bad in [
        {"interrupt": []},
        {"is_sub": False},
        {"action": "Click"},
        {"next": ["Missing"]},
        {"action": "StopTask", "enabled": False},
        {"next": ["[JumpBack]Gate"]},
        {"action": "Shell"},
        {"anchor": {}},
        {"attach": {}},
        {"timeout": -1},
        {"pre_wait_freezes": {"timeout": -1}},
        {**nodes["BattleButton"], "roi": [0, 0, 0, 0]},
        {**nodes["BattleButton"], "roi": [0, 0, 1, 1], "roi_offset": [0, 0, 1679, 719]},
        {**nodes["OpenWorldChecked"], "action": "Swipe", "end": [80, 120], "begin_offset": [90, 90, 0, 0]},
        {**nodes["OpenWorldChecked"], "target_offset": [400, 0, 0, 0]},
        {**nodes["OpenWorldChecked"], "all_of": ["Locate"]},
        {**nodes["OpenWorldChecked"], "all_of": ["Bad"]},
    ]:
        with pytest.raises(ValueError):
            check_node("Bad", bad, {**nodes, "Bad": bad}, spec, {})


@pytest.mark.parametrize("width,height", [(1920, 1080), (2560, 1080), (1024, 576)])
def test_short_side(width, height):
    dev = device_for(np.full((height, width, 3), 173, dtype=np.uint8))
    image = dev.screenshot()
    h, w = image.shape[:2]
    assert h == 720 and abs(w - 720 * width / height) <= 1
    assert dev.runtime.bridge.cached_image.shape == image.shape
    assert dev.has_cached_screenshot() and dev._image_time > 0


def decode(buf):
    return cv2.imdecode(np.frombuffer(buf, np.uint8), cv2.IMREAD_COLOR)


def test_pipeline_frame_coverage(monkeypatch):
    # Two misses exercise internal retries. No dev.screenshot() call during the task.
    frames = [scene(), scene(), scene("Island"), scene("Island")]
    for i, frame in enumerate(frames):
        frame[360:450, 120:360] = (0, 0, 255) if i % 2 == 0 else (255, 0, 0)
    events = []
    backend = SimpleNamespace(
        inited=True,
        config_name="Memory",
        preview_requested=SimpleNamespace(get_and_clear=lambda: True),
        send=lambda event: events.append(event) or Lock(),
    )
    monkeypatch.setattr("alasio.device.base.BackendBridge", lambda: backend)
    dev = device_for(*frames)

    class Sink(ControllerEventSink):
        def on_raw_notification(self, controller, msg, details):
            notifications.append((msg, details.get("action")))

    notifications = []
    dev.runtime.bridge.add_sink(Sink())
    proof = dev.run("Locate", {"Island"})
    assert proof.nodes == ("Locate", "IslandFirst", "Island")
    errors = list(dev.screenshot_deque_iter())
    assert proof.frames == dev.driver.count == dev._screenshot_epoch == len(errors) == len(events) == 4
    assert np.array_equal(dev.runtime.bridge.cached_image, frames[-1])
    assert np.array_equal(dev.image, frames[-1][:, :, ::-1])
    for frame, event, (name, data) in zip(frames, events, errors, strict=True):
        assert event.t == "Preview" and event.v[:8] == b"Preview_"
        expected = frame[405, 220].astype(int)
        assert np.max(np.abs(decode(event.v[16:])[202, 110].astype(int) - expected)) <= 3
        assert name.endswith(".webp") and np.array_equal(decode(data), frame)
    print(
        "PipelineTask inputs, previews, history:",
        proof.frames,
        len(events),
        len(errors),
        "outer notifications:",
        notifications,
    )
    backend.preview_requested.get_and_clear = lambda: False
    dev.screenshot()
    assert len(events) == 4 and len(dev.screenshot_deque) == 5


def test_capture_failure_never_reuses_cache():
    dev = device_for(scene("Island"))
    dev.screenshot()
    lost = np.empty((0, 0, 3), np.uint8)
    dev.driver.frames[0] = lost
    with pytest.raises(CaptureError):
        dev.screenshot()
    assert dev.image is None and dev._image_time == 0 and len(dev.screenshot_deque) == 1
    dev.driver.frames.clear()
    dev.driver.frames.extend([lost, scene("Island")])
    with pytest.raises(CaptureError):
        dev.run("OpenWorld", {"World"})
    assert dev.image is None and not dev.driver.inputs and len(dev.screenshot_deque) == 1
    assert dev.screenshot() is not None


def test_all_directed_routes():
    # A simulated client moves only when a real Maa click lands inside the correct UI control.
    dev = device_for()
    positions = {
        "Island": [((688, 628, 64, 72), "World"), ((589, 245, 106, 146), "Gate")],
        "World": [((1180, 630, 72, 68), "Island")],
        "Gate": [((798, 641, 93, 59), "Destinations")],
        "Destinations": [((1206, 35, 50, 48), "Island")],
    }
    screens = {page: scene(page) for page in positions}

    def click(x, y):
        nonlocal current
        for (left, top, w, h), dest in positions[current]:
            if left <= x < left + w and top <= y < top + h:
                current = dest
                dev.driver.frames[0] = screens[current]
                dev.driver.inputs.append((x, y))
                return True
        return False

    dev.driver.click = click
    lengths = ((0, 1, 1, 2), (1, 0, 2, 3), (2, 3, 0, 1), (1, 2, 2, 0))
    for (i, start), (j, target) in product(enumerate(dev.manifest.pages), repeat=2):
        current = dev.manifest.pages[start]
        dev.driver.frames.clear()
        dev.driver.frames.append(screens[current])
        dev.driver.inputs.clear()
        assert NavService(dev).go(target) == target
        assert current == dev.manifest.pages[target]
        assert len(dev.driver.inputs) == lengths[i][j]


def test_late_offer_rechecks():
    dev = device_for(scene("Island"), scene("Island", "Offer"), scene("Island"), scene("Island"))
    proof = dev.run("Locate", {"Island"})
    assert proof.nodes[-4:] == ("IslandFirst", "LateOffer", "IslandAfterOffer", "Island")
    assert proof.frames == 4 and len(dev.driver.inputs) == 1


@pytest.mark.parametrize("layer", ["Offer", "Platform"])
def test_overlay_between_locate_and_input(layer):
    overlay = scene("Island", layer)
    dev = device_for(scene("Island"), scene("Island"), overlay, scene("World"))
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    assert not dev.driver.inputs
    dev.driver.frames.clear()
    dev.driver.frames.extend([overlay, overlay])
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    [(x, y)] = dev.driver.inputs
    assert y < 125 and (x > 1200 if layer == "Offer" else x < 220)
    dev.driver.inputs.clear()
    dev.driver.frames.clear()
    dev.driver.frames.extend([scene("Island"), scene("World", layer)])
    with pytest.raises(Takeover, match="PipelineStopped"):
        dev.run("OpenWorld", {"World"})
    assert len(dev.driver.inputs) == 1


def test_platform_stop_is_not_success():
    overlay = scene("Platform")
    dev = device_for(overlay)
    raw = dev.runtime.tasker.post_task("Locate").wait()
    assert raw.succeeded and raw.get().nodes[-1].action.action == "StopTask"
    assert len(dev.driver.inputs) == 1
    dev.driver.inputs.clear()
    with pytest.raises(Takeover, match="PipelineStopped"):
        dev.run("Locate", {"RepeatedPlatform"})
    [(x, y)] = dev.driver.inputs
    assert 151 <= x < 212 and 82 <= y < 120
    dev.driver.frames.extend([scene("Island"), scene("Island")])
    assert NavService(dev).go("home") == "home"
    assert len(dev.driver.inputs) == 2


def test_unknown_pending_and_old_results():
    # No settlement UI is actionable. A stale panel may retain the bottom row of island buttons.
    dev = device_for()
    with pytest.raises(Takeover, match="InvalidEntry"):
        dev.run("SelectGateChecked", {"Gate"})
    # Synthetic old results board with reward tiles and two buttons. It has no
    # ticket or destination anchors. Never import Phase 2 settlement screenshots.
    old = scene("World") // 3
    old[96:665, 115:1165] = (32, 53, 80)
    for x in range(210, 1050, 125):
        old[260:365, x : x + 100] = (118, 153, 185)
    for x in (420, 670):
        old[550:625, x : x + 190] = (39, 141, 227)
    dev.driver.frames.append(old)
    with pytest.raises(UnknownPage):
        NavService(dev).go("home")
    assert not dev.driver.inputs
    for keys in [(), ("Pending",), ("Island", "Pending"), ("Island", "Info")]:
        dev.driver.frames.clear()
        dev.driver.frames.append(scene(*keys))
        with pytest.raises((UnknownPage, Takeover)):
            NavService(dev).go("map")
        assert not dev.driver.inputs
    dev.driver.frames[0] = scene("World")
    with pytest.raises(Takeover, match="UnexpectedTerminal"):
        dev.run("Locate", {"Island"})
    dev.driver.frames[0] = scene("Island")
    dev.driver.frames[0][100:550] = 0
    with pytest.raises(UnknownPage):
        NavService(dev).go("portal")
    assert not dev.driver.inputs


def test_failed_input_latches_until_review(monkeypatch):
    dev = device_for(scene("Island"), scene("World"))

    def broken(*args):
        raise RuntimeError("driver error")

    monkeypatch.setattr(dev.driver, "post_click", broken)
    for entry in ["OpenWorld", "Locate"]:
        with pytest.raises(Takeover, match="InputUnconfirmed"):
            dev.run(entry, {"World"})
    assert dev.image is None and dev.driver.inputs == []


def test_popup_policy():
    dev = device_for(scene("Island", "Offer"), handle_common_popups=False)
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    assert not dev.driver.inputs
    dev.driver.frames.extend([scene("Island"), scene("Island")])
    dev.handle_common_popups = True
    assert NavService(dev).go("home") == "home"
    assert len(dev.driver.inputs) == 1


@pytest.mark.parametrize("layer", ["Offer", "Web"])
@pytest.mark.parametrize("partial", [False, True])
def test_stacked_platform_never_clicks_through(layer, partial):
    frame = scene("Island", layer, "Platform")
    if partial:
        frame[82:120, 151:212] = 0
    dev = device_for(frame)
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    assert not dev.driver.inputs
    dev.driver.frames.clear()
    dev.driver.frames.extend([scene("Platform"), frame])
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    [(x, y)] = dev.driver.inputs
    assert 151 <= x < 212 and 82 <= y < 120


@pytest.mark.parametrize("width", [1280, 1600, 1680])
def test_centered_panels_native_boxes(width):
    """At 21:9 the same dialog moves 200px. Test the hit rectangle, including rejection nodes."""
    dev = device_for()
    shift = (width - 1280) // 2
    cases = [
        ("Title", "Title", 559),
        ("Loading", "Loading", 510),
        ("Offer", "Offer", 1222),
        ("OfferAlt", "Offer", 1230),
        ("Notice", "Notice", 1005),
        ("Platform", "Platform", 151),
        ("Pending", "Blocked", 423),
        ("Info", "BlockInfo", 584),
        ("Web", "Web", 1103),
    ]
    for key, terminal, x in cases:
        dev.driver.frames.clear()
        dev.driver.frames.append(scene(key, width=width))
        job = dev.runtime.tasker.post_task(dev.manifest.entry_for("observe")).wait()
        assert job.succeeded
        last = job.get().nodes[-1]
        assert last.name == terminal
        assert abs(last.recognition.box.x - (x + shift)) <= 1, (width, key, last.recognition.box)
        assert (last.action.action == "StopTask") == (key in {"Pending", "Info"})
    assert dev.driver.inputs == []


@pytest.mark.parametrize("width", [1280, 1680])
def test_centered_actions_native_hits(width):
    # Independent coordinates from the audited 720p crops. A frame changes only after an actual input.
    cases = [
        ("Title", 559, 585, 160, 49),
        ("Offer", 1222, 66, 42, 39),
        ("Notice", 1005, 101, 39, 42),
        ("Web", 1103, 638, 54, 54),
        ("Platform", 151, 82, 61, 38),
    ]
    dev = device_for()

    def click(x, y):
        dev.driver.inputs.append((x, y))
        dev.driver.frames[0] = scene("Island", width=width)
        return True

    dev.driver.click = click
    for panel, left, top, w, h in cases:
        dev.driver.inputs.clear()
        dev.driver.frames.clear()
        dev.driver.frames.append(scene(panel, width=width))
        assert NavService(dev).go("home") == "home"
        [(x, y)] = dev.driver.inputs
        x -= (width - 1280) // 2
        assert left <= x < left + w and top <= y < top + h, (panel, x, y)


def test_unknown_offer_with_only_close_icon_stops():
    # The close glyph alone is insufficient authority to click through a new promotion.
    frame = scene("Island", "Offer", width=1680)
    frame[62:110, 388:778] = 0
    dev = device_for(frame)
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    assert not dev.driver.inputs


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize(
    ("layers", "missing"),
    [
        (("Notice",), (605, 88, 70, 38)),
        (("Web",), (195, 650, 180, 38)),
        (("Platform",), (522, 86, 239, 44)),
        (("Offer", "Web"), (188, 62, 390, 48)),
    ],
)
def test_partial_panel_blocks_underlying_input(width, layers, missing):
    frame = scene("Island", *layers, width=width)
    left, top, w, h = missing
    left += (width - 1280) // 2
    frame[top : top + h, left : left + w] = 0
    dev = device_for(frame)
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("map")
    assert not dev.driver.inputs


def startup_frame(width, *parts, layers=("Island",)):
    """Place only public controls on top of a live-looking page, including partial panels."""
    patches = {
        "calendar": ("zh_cn/calendar_banner.png", 944, 127),
        "calendar_x": ("common/calendar_close.png", 1115, 21),
        "pass": ("zh_cn/dungeon_pass.png", 295, 62),
        "pass_x": ("common/close_offer.png", 1222, 66),
        "mail": ("zh_cn/mailbox_tab.png", 208, 50),
        "footer": ("zh_cn/offer_footer.png", 581, 675),
        "shop": ("common/promotional_shop.png", 25, 581),
        "season": ("common/promotional_close.png", 1228, 67),
        "light": ("common/promotional_light.png", 1228, 67),
    }
    frame = scene(*layers, width=width)
    for key in parts:
        name, left, top = patches[key]
        tile = decode((BUNDLE / "image" / name).read_bytes())
        h, w = tile.shape[:2]
        left += (width - 1280) // 2
        frame[top : top + h, left : left + w] = tile
    return frame


@pytest.mark.parametrize("width", [1280, 1680])
def test_startup_web_calendar_and_mail_stop(width):
    shift = (width - 1280) // 2
    web = scene("Web", width=width)
    calendar = startup_frame(width, "calendar", "calendar_x")
    mail = startup_frame(width, "mail")
    dev = device_for(web, web, calendar, mail)
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("home")
    assert dev.driver.inputs == [(1130 + shift, 665)] * 2 + [(1147 + shift, 55)]
    assert dev.driver.count == 4

    for last in ("third", "partial", "stacked"):
        frame = web.copy()
        if last == "partial":
            frame[650:688, 195 + shift : 375 + shift] = 0
        if last == "stacked":
            frame = startup_frame(width, "calendar_x", layers=("Web",))
        dev.driver.frames.clear()
        dev.driver.inputs.clear()
        dev.driver.frames.extend([web, web, frame] if last == "third" else [web, frame])
        with pytest.raises(Takeover, match="PipelineStopped"):
            NavService(dev).go("home")
        assert dev.driver.inputs == [(1130 + shift, 665)] * (2 if last == "third" else 1)


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("late", [False, True])
def test_offer_then_pass_only_closes_and_rechecks(width, late):
    shift = (width - 1280) // 2
    home = scene("Island", width=width)
    offer = scene("Offer", width=width)
    panel = startup_frame(width, "pass", "pass_x")
    dev = device_for(*([home] if late else []), offer)

    def click(x, y):
        dev.driver.inputs.append((x, y))
        dev.driver.frames[0] = panel if len(dev.driver.inputs) == 1 else home
        return True

    dev.driver.click = click
    proof = dev.run("Locate", {"Island"})
    assert proof.nodes[-2:] == ("IslandAfterOffer" if late else "IslandFirst", "Island")
    first, second = dev.driver.inputs
    assert 1222 <= first[0] - shift < 1264 and 66 <= first[1] < 105
    assert second == (1243 + shift, 85)


@pytest.mark.parametrize("width", [1280, 1680])
def test_startup_guards_never_click_through(width):
    dev = device_for()
    for panel in ("calendar", "pass"):
        full = startup_frame(width, panel, panel + "_x")
        cases = [
            (False, [full]),
            (False, [scene("Island", width=width), full]),
            (True, [startup_frame(width, panel)]),
            (True, [startup_frame(width, panel + "_x")]),
            (True, [startup_frame(width, panel, panel + "_x", "mail")]),
            (True, [startup_frame(width, panel, panel + "_x", layers=("Web",))]),
            (True, [scene("Island", width=width), scene("Island", width=width), full]),
        ]
        for enabled, frames in cases:
            dev.handle_common_popups = enabled
            dev.driver.frames.clear()
            dev.driver.frames.extend(frames)
            with pytest.raises(Takeover, match="PipelineStopped"):
                NavService(dev).go("map")
            assert not dev.driver.inputs


@pytest.mark.parametrize("width", [1280, 1680])
def test_late_mailbox_blocks_task_input_on_the_island(width):
    frame = startup_frame(width, "mail")
    for file, x in [("energy", 523), ("temple", 690)]:
        patch = decode((BUNDLE / "image/common/harvest" / (file + ".png")).read_bytes())
        frame[260 : 260 + patch.shape[0], x : x + patch.shape[1]] = patch
    dev = device_for(frame)
    step = dev.manifest.activities["harvest"].commands["energy"]
    assert dev.runtime.observation().match([step.control])[0]
    with pytest.raises(Takeover, match="PipelineStopped"):
        dev.runtime.checked(step, lambda _: True)
    assert not dev.driver.inputs


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("enabled", [True, False])
def test_late_mailbox_prevents_reopening_gate_and_entering_a_destination(width, enabled):
    for kind in ("Gate", "Destinations"):
        dev = device_for(startup_frame(width, "mail", layers=(kind,)), handle_common_popups=enabled)
        step = (
            dev.manifest.battle.commands["reopen"]
            if kind == "Gate"
            else dev.manifest.activities["arena"].commands["shut"]
        )
        assert dev.runtime.observation().match([step.control])[0]
        with pytest.raises(Takeover, match="PipelineStopped"):
            dev.runtime.checked(step, lambda _: True)
        assert not dev.driver.inputs


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("blocked", [False, True])
def test_one_gate_input_waits_for_both_delayed_controls(width, blocked):
    island = scene("Island", width=width)
    driver_device = device_for(island)
    driver = driver_device.driver
    transition = np.zeros_like(island)
    target = scene("Gate", width=width)

    def enter(x, y):
        driver.inputs.append((x, y))
        driver.frames.clear()
        driver.frames.extend([transition] * 12)
        if blocked:
            # A visible target behind the modal must never outrank the stop.
            driver.frames.append(scene("Pending", "Gate", width=width))
        driver.frames.append(target)
        return True

    driver.click = enter
    if blocked:
        with pytest.raises(Takeover, match="PipelineStopped"):
            NavService(driver_device).go("portal")
    else:
        assert NavService(driver_device).go("portal") == "portal"
    [(x, y)] = driver.inputs
    assert 589 <= x - (width - 1280) // 2 < 695 and 245 <= y < 391
    assert driver.count >= 15


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("glyph", ["season", "light"])
def test_seasonal_offer_requires_shelf_footer_and_proven_close(width, glyph):
    shift = (width - 1280) // 2
    full = startup_frame(width, glyph, "shop", "footer", layers=("World",))
    dev = device_for()
    for enabled, screen in (
        (False, full),
        (True, startup_frame(width, glyph, "footer")),
        (True, startup_frame(width, glyph, "shop")),
        (True, startup_frame(width, "shop", "footer")),
        (True, startup_frame(width, glyph, "shop", "footer", "pass")),
    ):
        dev.handle_common_popups = enabled
        dev.driver.frames.clear()
        dev.driver.frames.append(screen)
        with pytest.raises(Takeover, match="PipelineStopped"):
            NavService(dev).go("map")
        assert not dev.driver.inputs
    dev.driver.frames.clear()
    dev.driver.frames.extend([full, scene("World", width=width)])
    assert NavService(dev).go("map") == "map"
    [(x, y)] = dev.driver.inputs
    assert 1228 <= x - shift < 1264 and 67 <= y < 102
