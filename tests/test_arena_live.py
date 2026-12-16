"""Reproduce the measured first-pick layout without storing private captures."""

from datetime import timedelta

import pytest

from sw_core import arena
from sw_core.contracts import LedgerError, Takeover
from tests.test_arena import NOW, run_frames, screen


def unnamed(width):
    sim = run_frames(width)
    first, ready, after = (sim.frames[i] for i in (2, 3, 8))
    first.fields["first_wings"] = "15/10"
    b = ready.box
    ready.tokens["opponent"] = []
    ready.covers = lambda area: area == sim.spec.surfaces["blank_name"]
    ready.set("stage", b(589, 3, 101, 38)).set("versus", b(582, 208, 116, 69))
    ready.set("team", b(145, 210, 98, 27), b(273, 139, 102, 29), b(273, 279, 102, 29), b(403, 209, 102, 29))
    ready.set("enemy", b(780, 213, 72, 21), b(911, 143, 72, 21), b(911, 283, 72, 21), b(1041, 213, 72, 21))
    ready.set("fee", (width - 200, 461, 60, 47)).set("start", (width - 234, 507, 133, 44))
    after.fields["again_wings"] = "14/10"
    after.tokens["again_lines"] = [
        ("格利迪", b(370, 294, 85, 36)),
        ("三11:58:02", b(487, 273, 166, 45)),
        ("正在准备", b(905, 281, 89, 34)),
    ]
    after.tokens["clock_digits"] = [("11:58:02", b(520, 278, 127, 30))]
    return sim


@pytest.mark.parametrize("width", [1280, 1680])
def test_unnamed_first_pick_needs_direct_verified_selection(width):
    sim = unnamed(width)
    assert not arena._team(sim.frames[3].view(), sim.spec.catalog, "n1")
    due = arena.visit(sim.ctx, arena.Options("n1"))
    assert due == NOW + timedelta(hours=11, minutes=58, seconds=2)
    assert sim.ctx.receipt("n1").values == dict(before=15, wings=14, capacity=10, cost=1, crystals=2)
    assert sim.calls.count("launch") == 1
    assert not sim.state.pending


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize(
    "case",
    ["stage", "versus", "team", "enemy", "shift", "fee", "blocked", "other", "unknown", "obscured", "late"],
)
def test_unnamed_ready_rechecked_on_payment_frame(width, case):
    sim = unnamed(width)

    def change(f):
        if case == "shift":
            f.rects["enemy"][0] = f.box(700, 156, 72, 21)
        elif case == "blocked":
            f.set("blocked", f.box(580, 3))
        elif case in ("other", "unknown"):
            f.tokens["opponent"] = [("拉扎克" if case == "other" else "Player", f.box(810, 90))]
        elif case == "obscured":
            f.covers = lambda _: False
        elif case == "late":
            sim.ctx.clock = lambda: NOW + timedelta(seconds=sim.spec.catalog["selection_seconds"] + 1)
        else:
            f.set(case)

    sim.before["launch"] = change
    with pytest.raises(Takeover):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert sim.calls[-1] == "firstPick" and sim.state.pending
    with pytest.raises(LedgerError):
        sim.resume()


def test_compact_selection_cannot_inherit_first_pick_authority():
    sim = unnamed(1280)
    row = screen("again")
    row.set("prize", row.box(779, 384, 32, 35)).set("wing", row.box(924, 362, 56, 34))
    row.tokens["again_lines"] = [
        ("格利迪", row.box(370, 396)),
        ("战斗", row.box(918, 393)),
        ("+10+2", row.box(711, 378, 140, 43)),
    ]
    sim.frames[:3] = [row]
    with pytest.raises(Takeover, match="UnconfirmedRivalTeam"):
        arena._fight(sim.ctx, "again", "n1", 0)
    assert sim.calls == ["againPick"] and sim.state.pending


@pytest.mark.parametrize("digits", ["", "1:57:51", "11:57:51", "11:70:55", "00:00:00"])
def test_hourglass_requires_an_independent_complete_clock(digits):
    f = unnamed(1280).frames[8]
    f.tokens["again_lines"][1] = "区11:57:51", f.box(487, 274, 153, 43)
    f.tokens["clock_digits"] = [(digits, f.box(519, 277, 116, 34))]
    if digits == "00:00:00":
        with pytest.raises(Takeover, match="InvalidRivalTimer"):
            arena._rivals(f.view(), f.spec.catalog)
    else:
        rows = arena._rivals(f.view(), f.spec.catalog)
        if digits == "11:57:51":
            assert rows["n1"].seconds == 43071
        else:
            assert "n1" not in rows


@pytest.mark.parametrize("named", [True, False])
def test_launch_requires_same_identity_evidence(named):
    sim = unnamed(1280)
    ready = sim.frames[3]
    name = screen("ready").tokens["opponent"]
    ready.tokens["opponent"] = name if named else []

    def switch(frame):
        frame.tokens["opponent"] = [] if named else name

    sim.before["launch"] = switch
    with pytest.raises(Takeover, match="ChangedFrame"):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert "launch" not in sim.calls and sim.state.pending


def test_unreadable_opponent_is_not_an_empty_header():
    from types import SimpleNamespace

    import numpy as np

    from sw_core.maa import Recognition

    field = unnamed(1280).spec.reads["opponent"]
    frame = Recognition(np.zeros((720, 1280, 3), dtype=np.uint8), lambda *_: result)
    result = SimpleNamespace(hit=False, all_results=[], filtered_results=[])
    assert frame.items(field, None) == []
    result.all_results.append(SimpleNamespace(text="Player", score=0.63, box=(810, 133, 84, 26)))
    with pytest.raises(Takeover, match="PartialField"):
        frame.items(field, None)
    result = None
    with pytest.raises(Takeover, match="PartialField"):
        frame.items(field, None)


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("kind", ["first", "again"])
@pytest.mark.parametrize("action", ["Next", "Pick", "Close"])
def test_rival_list_rejects_foreign_cross_on_input_frame(width, kind, action):
    sim = unnamed(width)
    row = screen(kind, width)
    if kind == "again" and action == "Pick":
        row.set("prize", row.box(779, 384, 32, 35)).set("wing", row.box(924, 362, 56, 34))
        row.tokens["again_lines"] = [
            ("格利迪", row.box(370, 396)),
            ("战斗", row.box(918, 393)),
            ("+10+2", row.box(711, 378, 140, 43)),
        ]
    sim.frames[:] = [row]
    row.set("news_close", *row.rects["close"])
    assert arena._list_cross(row.view())
    sim.before[kind + action] = lambda f: f.set("news_close", f.box(965, 97, 39, 42))
    with pytest.raises(Takeover, match="UnexpectedRivalOverlay"):
        if action == "Pick":
            arena._fight(sim.ctx, kind, "n1", 0)
        elif action == "Close":
            arena._close(sim.ctx.panel, kind)
        else:
            list(arena._pages(sim.ctx.panel, kind))
    assert not sim.calls
