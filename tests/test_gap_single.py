"""Single-run evidence guards independent of OCR models and masked captures."""

from types import SimpleNamespace

import pytest

from sw_core.contracts import Screen, Takeover
from sw_core.gap import SingleRun
from tests.test_gap import SPEC


def single(target):
    run = SingleRun(SimpleNamespace(device=SimpleNamespace(manifest=SPEC), spec=SPEC.battle))
    run.target = SPEC.battle.targets[target]
    run.floor = run.target.level or "floor-b"
    return run


@pytest.mark.parametrize("width", [1280, 1680])
def test_first_stage_requires_successor_and_separate_quote(width):
    run = single("GarenOutskirts")
    spec = SPEC.activities["gap"]
    button = (width - 131, 257, 60, 38)
    following = (width - 131, 389, 60, 38)
    label = (width - 584, 201, 211, 38)
    controls = {spec.commands["episode"].control: [button], spec.signals["NextEpisode"]: [following]}
    prices = {button: ("3",), following: ("3",)}
    fields = {
        "chapter": (run.target.title,),
        "story_difficulty": ("", run.target.difficulty),
        "story_successor": ("", run.target.successor),
    }

    def match(name, box=None):
        if name == "story_cost":
            return prices.get(box)
        if name == "story_successor":
            assert box == label
        return fields.get(name)

    frame = SimpleNamespace(boxes=controls.get, items=lambda *_: [(("", run.target.level), label)])
    view = SimpleNamespace(spec=spec, frame=frame, match=match)
    assert run._quote(view)[1] == 3
    for item in tuple(fields):
        original = fields.pop(item)
        with pytest.raises(Takeover):
            run._quote(view)
        fields[item] = original
    del prices[following]
    with pytest.raises(Takeover, match="UnverifiedChapterProgress"):
        run._quote(view)
    controls[spec.signals["NextEpisode"]] = [button]
    with pytest.raises(Takeover, match="UnverifiedChapterProgress"):
        run._quote(view)


@pytest.mark.parametrize("missing", ["selected", "complete", "fight", "price", "dungeons", "floors"])
def test_selected_dungeon_and_complete_stamp_must_share_their_rows(missing):
    run = single("Water")
    boxes = {
        "selected": [(488, 609, 25, 43)],
        "complete": [(677, 623, 76, 28)],
        "fight": [(1029, 618, 70, 39)],
    }
    rows = {
        "dungeons": [(("", run.target.title), (295, 617, 170, 42))],
        "floors": [(("floor-a", "7"), (670, 466, 120, 43)), (("floor-b", "8"), (671, 580, 137, 41))],
        "price": [(("", "6"), (1062, 584, 30, 31))],
    }
    view = SimpleNamespace(boxes=boxes.get, items=lambda key, *_: rows[key])
    assert run._quote(view)[1] == 6
    if missing in boxes:
        x, y, w, h = boxes[missing][0]
        boxes[missing] = [(x, y - 113, w, h)]
    elif missing == "floors":
        rows[missing][0] = (("floor-a", "5"), (670, 466, 120, 43))
    elif missing == "dungeons":
        rows[missing][0] = (("", SPEC.battle.targets["Fire"].title), (295, 617, 170, 42))
    else:
        rows[missing].clear()
    with pytest.raises(Takeover):
        run._quote(view)


@pytest.mark.parametrize("kind", ["receipt", "essence", "event"])
def test_reject_ambiguous_or_misplaced_reward_controls(kind):
    box = (875, 177, 33, 34) if kind == "receipt" else (604, 615, 72, 47)
    view = SimpleNamespace(width=1280, kind=kind, boxes=lambda _: [box])
    assert SingleRun._reward(view)
    view.width = 1680
    assert not SingleRun._reward(view)
    view.boxes = lambda _: [box, box]
    with pytest.raises(Takeover):
        SingleRun._reward(view)


def test_unowned_or_unexpected_loot_cannot_issue_a_confirmation():
    run = single("GarenOutskirts")
    run.result = Screen("single_result", {"won": True})
    calls = []
    run.panel.act = lambda step, _: calls.append(step) or {"advance": "chest", "open": "essence"}[step]
    with pytest.raises(Takeover, match="UnownedSingle"):
        run.act("close_single", None)
    result = run.result
    with pytest.raises(Takeover, match="UnexpectedDailyReward"):
        run.act("close_single", result)
    with pytest.raises(Takeover, match="UnownedSingle"):
        run.act("close_single", result)
    assert calls == ["advance", "open"]
