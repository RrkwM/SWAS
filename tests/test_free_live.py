"""Regression coverage for the map pan, shared close button and single-item previews."""

import cv2
import numpy as np
import pytest

from sw_core import freebies
from sw_core.contracts import Takeover
from sw_core.foreground import Panel
from sw_core.resources import BUNDLE
from tests.memory import device_for, scene
from tests.test_freebies import Client


@pytest.mark.parametrize("width", [1280, 1680])
def test_rift_marker_tracks_map_pan_and_rejects_duplicate(width):
    board = scene("World", width=width)
    icon = cv2.imdecode(
        np.frombuffer((BUNDLE / "image/common/freebies/rift_map.png").read_bytes(), np.uint8), 1
    )
    height, span = icon.shape[:2]
    positions = (width // 2 - 205, width // 2 + 158)
    frames = []
    for x in positions:
        frame = board.copy()
        frame[222 : 222 + height, x : x + span] = icon
        frames.append(frame)
    dev = device_for(*frames, np.maximum(*frames))
    panel = Panel(dev, "freebies", lambda: None)
    for x in positions:
        assert freebies._one(panel.view("world"), "rift_open") == (x, 222, span, height)
    assert freebies._one(panel.view("world"), "rift_open") is None
    assert not dev.driver.inputs


@pytest.mark.parametrize("command", ["mail_gift", "mail_close", "rewards_preview"])
def test_shared_mailbox_cross_still_blocks_notice_title(command):
    dev = device_for(scene("Notice", width=1680))
    panel = Panel(dev, "freebies", lambda: None)
    with pytest.raises(Takeover, match="PipelineStopped"):
        panel.act(command)
    assert not dev.driver.inputs


@pytest.mark.parametrize("width", [1280, 1680])
def test_single_item_without_verified_check_is_cancelled(width):
    client = Client(width)
    client.page("island")
    inbox = client.then("mail_open")
    inbox.mark("energy_only", client.positioned(126, 143)).mark(
        "rewards_preview", client.positioned(329, 143)
    )
    summary = client.then("rewards_preview", "summary")
    summary.mark("rewards_collect", client.positioned(-168, 623))
    client.then("rewards_cancel", box=client.positioned(90, 625))
    client.then("mail_close")
    ctx = client.start()
    freebies.visit(ctx, freebies.Options(rewards=True))
    client.complete()
    assert ctx.receipt("rewards").status == "declined"
    assert [name for name, _ in client.actions] == [
        "mail_open",
        "rewards_preview",
        "rewards_cancel",
        "mail_close",
    ]


@pytest.mark.parametrize("width", [1280, 1680])
def test_bulk_preview_recognizes_mail_energy_without_text(width):
    tile = cv2.imdecode(np.frombuffer((BUNDLE / "image/common/rb_mail_energy.png").read_bytes(), np.uint8), 1)
    board = np.zeros((720, width, 3), np.uint8)
    x = width // 2 + 210
    board[292 : 292 + tile.shape[0], x : x + tile.shape[1]] = tile
    dev = device_for(board)
    node = dev.manifest.activities["freebies"].signals["unsafe_mail"]
    assert dev.runtime.observation().match([node])[0] == node and not dev.driver.inputs


@pytest.mark.parametrize("action", ["mail_gift", "rewards_preview", "mail_close"])
def test_mail_actions_refuse_a_different_close_key(action):
    client = Client(1680)
    box = client.page("mailbox")
    box.mark("news_close", client.positioned(367, 90))
    client.then(action)
    with pytest.raises(Takeover, match="UnexpectedMailOverlay"):
        freebies._act(client.start().panel, action)
    assert not client.actions
