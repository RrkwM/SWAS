"""Click-frame OCR drift, complete reward titles and the locked legacy page."""

import pytest

from sw_core import maze
from sw_core.contracts import Takeover
from tests.test_maze import run_frames, screen, simulation

MIDDLE = maze.Options(1, "speed", "stop", "middle", chest_policy="order")
CYCLE = maze.Options(claim_cycle=True)


def _chest(width):
    sim = run_frames(width)
    chest, rune = sim.frames[8:10]
    chest.tokens["sets"] = [
        ("猛攻", chest.box(452, 259, 61, 32)),
        ("刀刃", chest.box(610, 260, 59, 32)),
        ("保护", chest.box(768, 259, 59, 32)),
    ]
    rune.tokens["reward_set"] = [
        ("", rune.box(399, 232, 51, 9)),
        ("广", rune.box(430, 190, 10, 8)),
        ("刀刃符文(4)", rune.box(547, 176, 183, 47)),
    ]
    return sim


@pytest.mark.parametrize("width", [1280, 1680])
def test_middle_set_drift_and_icon_fragments(width):
    sim = _chest(width)

    def drift(frame):
        frame.tokens["sets"][1] = ("刀刃", frame.box(611, 259, 58, 33))

    sim.before["choose"] = drift
    assert maze.visit(sim.ctx, MIDDLE) == sim.ctx.midnight
    x, y, w, h = sim.restricted["choose"]
    assert (x, y, w, h) == (width // 2 - 36, 255, 71, 42)
    assert sim.calls.count("choose") == sim.calls.count("keep") == 1
    assert sim.ctx.receipt("lamps").status == "won" and not sim.state.pending


@pytest.mark.parametrize("risk", ["name", "moved", "enlarged", "swapped"])
def test_choice_drift_cannot_change_the_authorized_set_or_slot(risk):
    sim = _chest(1280)

    def change(frame):
        labels = frame.tokens["sets"]
        if risk == "swapped":
            labels[0] = ("刀刃", labels[0][1])
            labels[1] = ("猛攻", labels[1][1])
        elif risk == "name":
            labels[1] = ("刀刀", labels[1][1])
        elif risk == "enlarged":
            labels[1] = ("刀刃", (590, 260, 99, 32))
        else:
            labels[1] = ("刀刃", (620, 260, 59, 32))

    sim.before["choose"] = change
    with pytest.raises(Takeover):
        maze.visit(sim.ctx, MIDDLE)
    assert "choose" not in sim.calls and sim.state.pending and not sim.ctx.receipt("lamps")


@pytest.mark.parametrize("box", [(520, 260, 240, 32), (590, 246, 100, 60), (516, 260, 138, 32)])
def test_choice_restrict_must_only_cover_one_label(box):
    sim = _chest(1280)
    sim.frames[8].tokens["sets"][1] = ("刀刃", box)
    with pytest.raises(Takeover):
        maze.visit(sim.ctx, MIDDLE)
    assert "choose" not in sim.calls and sim.state.pending


@pytest.mark.parametrize("risk", ["split", "duplicate", "other", "changed", "close"])
def test_title_must_be_whole_unique_and_still_present_when_keeping(risk):
    sim = _chest(1280)
    rune = sim.frames[9]
    tokens = rune.tokens["reward_set"]
    if risk == "split":
        tokens[-1:] = [("刀刃", (547, 176, 68, 47)), ("符文(4)", (615, 176, 115, 47))]
    if risk in ("duplicate", "other"):
        tokens.append(("刀刃符文(4)" if risk == "duplicate" else "猛攻符文(4)", (392, 170, 154, 48)))
    if risk == "changed":
        sim.before["keep"] = lambda f: f.tokens["reward_set"].pop()
    if risk == "close":
        rune.set("rune_x")
    with pytest.raises(Takeover):
        maze.visit(sim.ctx, MIDDLE)
    assert "keep" not in sim.calls and sim.state.pending and not sim.ctx.receipt("lamps")


def _world(width):
    frame = screen("world", width)
    return frame.set("entry").set("map_labels", frame.box(190, 269, 105, 41), frame.box(593, 396, 112, 32))


@pytest.mark.parametrize("width", [1280, 1680])
def test_map_drag_rechecks_one_anchor_and_stops_at_no_progress(width):
    sim = simulation([_world(width), _world(width), screen("world", width), screen("board", width)])
    for command in ("east", "west"):
        sim.before[command] = lambda f: f.set("map_labels", f.box(592, 393, 113, 35))
    assert maze._enter(sim.ctx.panel)
    assert sim.calls == ["map", "east", "west", "locate"]
    assert sim.restricted["east"] == sim.restricted["west"] == (width // 2 - 65, 382, 148, 60)


@pytest.mark.parametrize("risk", ["entry", "moved", "missing", "duplicate"])
def test_map_drag_requires_a_stable_anchor_without_an_entry(risk):
    sim = simulation([_world(1280), screen("world")])

    def change(frame):
        if risk == "entry":
            frame.set("entry", frame.box(477, 218, 220, 40))
        elif risk == "duplicate":
            frame.rects["map_labels"].append(frame.box(592, 393, 113, 35))
        elif risk == "missing":
            frame.set("map_labels")
        else:
            frame.set("map_labels", frame.box(610, 393, 113, 35))

    sim.before["east"] = change
    with pytest.raises(Takeover):
        maze._enter(sim.ctx.panel)
    assert sim.calls == ["map"]


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("previous", [None, "claimed", "collected"])
def test_locked_cycle_is_an_independent_observation(width, previous):
    sim = simulation([screen(k, width) for k in ("world", "board", "locked_cycle", "board", "world")])
    if previous:
        sim.ctx.note("legacy", previous, cycle=739960, points=320)
    original = sim.ctx.receipt("legacy")
    assert maze.visit(sim.ctx, CYCLE) == sim.ctx.midnight
    assert sim.calls == ["map", "locate", "rewards", "closeLocked", "leave"]
    locked = sim.ctx.receipt("locked_cycle")
    assert locked.status == "observed" and not locked.values
    assert sim.ctx.receipt("legacy") == original and not sim.state.pending


@pytest.mark.parametrize(
    "risk", ["reward_title", "legacy_lock", "claim", "taken", "personal", "period", "score", "wrong_close"]
)
def test_ambiguous_locked_cycle_cannot_close_or_write_a_receipt(risk):
    sim = simulation([screen("world"), screen("board"), screen("locked_cycle"), screen("board")])

    def change(frame):
        if risk in ("reward_title", "legacy_lock"):
            frame.set(risk)
        elif risk in ("claim", "taken", "personal"):
            frame.set(risk, frame.box(832, 341, 69, 48))
        elif risk == "wrong_close":
            frame.set("room_x", frame.box(70, 31, 46, 40))
        elif risk == "period":
            frame.fields.update(period="2026.12.10~2026.12.23")
        else:
            frame.tokens["personal"] = [("个人积分:300/300", frame.box(553, 230, 142, 35))]

    sim.before["closeLocked"] = change
    with pytest.raises(Takeover):
        maze.visit(sim.ctx, CYCLE)
    assert sim.calls[-1] == "rewards"
    assert not sim.ctx.receipt("locked_cycle") and not sim.ctx.receipt("legacy") and not sim.state.pending


def test_lock_notice_on_a_claimable_page_blocks_collection():
    cycle = screen("cycle")
    cycle.set("legacy_lock", cycle.box(400, 160, 480, 33))
    sim = simulation([screen("world"), screen("board"), cycle])
    with pytest.raises(Takeover, match="UnverifiedLegacy"):
        maze.visit(sim.ctx, CYCLE)
    assert "collect" not in sim.calls and not sim.state.pending
