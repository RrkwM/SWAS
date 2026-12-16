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


@pytest.mark.parametrize("kind", ["receipt", "essence", "event", "item", "unit"])
def test_reject_ambiguous_or_misplaced_reward_controls(kind):
    box = (875, 177, 33, 34) if kind == "receipt" else (604, 615, 72, 47)
    view = SimpleNamespace(
        width=1280,
        kind=kind,
        boxes=lambda _: [box],
        has=lambda _: False,
        items=lambda _: [],
        spec=SPEC.activities["gap"],
    )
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
        run.act("close_single", result, admit=lambda: True)
    with pytest.raises(Takeover, match="UnownedSingle"):
        run.act("close_single", result, admit=lambda: True)
    assert calls == ["advance", "open"]


@pytest.mark.parametrize("category", ["item", "unit", "event", "essence"])
def test_reward_cannot_click_through_a_purchase_or_disposal(category):
    view = SimpleNamespace(
        kind=category,
        width=1280,
        boxes=lambda _: [(603, 529, 74, 48)],
        has=lambda name: name == "unsafe_loot",
    )
    assert not SingleRun._reward(view)


@pytest.mark.parametrize("target", ["GarenOutskirts", "Water"])
@pytest.mark.parametrize("category", ["item", "unit", "event"])
@pytest.mark.parametrize("chest", [True, False])
def test_common_drop_exits_only_via_owned_victory_and_single_confirm(target, category, chest):
    run = single(target)
    result = run.result = Screen("single_result", {"won": True})
    steps = [("advance", "chest"), ("open", category)] if chest else [("advance", category)]
    if category != "event":
        steps.append((category, "event"))
    steps.extend([("event", "menu"), ("world", "world")])

    def act(key, check):
        name, dest = steps.pop(0)
        assert key == name and dest in run.panel.spec.commands[key].targets and check
        if key in {"item", "unit", "event"}:
            assert check(
                SimpleNamespace(
                    kind=key,
                    width=1680,
                    boxes=lambda _: [(812, 540, 56, 35)],
                    has=lambda _: False,
                    items=lambda _: [],
                    spec=SPEC.activities["gap"],
                )
            )
        return dest

    run.panel.act = act
    run.panel.clean = lambda: None
    assert run.act("close_single", result, admit=lambda: True).kind == "idle"
    assert not steps
    with pytest.raises(Takeover, match="UnownedSingle"):
        run.act("close_single", result, admit=lambda: True)


def test_extra_reward_is_structural_and_not_a_seasonal_item_allowlist():
    import json
    import re

    from sw_core.resources import BUNDLE

    spec = SPEC.activities["gap"]
    flow = json.loads((BUNDLE / "pipeline/gap/flow.json").read_bytes())
    rules = json.loads((BUNDLE / "pipeline/gap/zh_cn/ocr.json").read_bytes())
    title, feature, quantity, ok = flow[spec.scenes["event"]]["all_of"]

    def matches(name, value):
        return any(re.search(p, value) for p in rules[name]["expected"])

    assert matches(title, "特别装饰 x1") and matches(title, "冬日幸运礼物×32")
    assert not any(matches(title, x) for x in ("礼品", "礼品X0", "x3", " x1", "礼品 x-3", "礼品 x8/99"))
    assert matches(feature, "掉落率提升") and matches(quantity, "当前持有量") and matches(ok, "确认")
    item, _, button = flow[spec.scenes["item"]]["all_of"]
    unit, rarity, same_button = flow[spec.scenes["unit"]]["all_of"]
    assert matches(item, "未知召唤书 x1") and matches(item, "魔法制作材料×2")
    assert not matches(item, "猛攻符文(3)") and not matches(item, "未知召唤书 x0")
    assert matches(unit, "彩虹怪") and matches(rarity, "2星") and not matches(rarity, "★★★★")
    assert button == same_button and matches(button, "确认")
    for risk in ("取消", "购买", "放弃", "出售", "使用水晶", "强化", "卖出", "支付", "需要花费"):
        assert matches(spec.signals["unsafe_loot"], risk)
        assert spec.reads["reward_risk"].parse(risk)
    for risk in ("5星", "四星", "六星", "★★★★"):
        assert spec.reads["reward_risk"].parse(risk)


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("variant", ["two", "shift", "outside", "extra", "rare", "purchase", "sale"])
def test_guard_entire_reward_panel_not_just_one_confirmation_strip(width, variant):
    center = width // 2
    button = (center - 30, 625, 60, 37)
    spec = SPEC.activities["gap"]
    boxes = {
        "unit": [button],
        "unit_name": [(center - 53, 165, 106, 35)],
        "stars": [(center - 38, 265, 76, 28)],
        "acknowledge": [button],
    }
    text = {"sale": "确认出售", "purchase": "消耗水晶购买", "rare": "5星"}.get(variant, "获得魔灵")
    field = spec.reads["reward_risk"]
    x, y, w, h = field.roi
    assert x < 0 < x + w and y < 300 < y + h
    view = SimpleNamespace(
        kind="unit",
        spec=spec,
        width=width,
        boxes=boxes.get,
        has=lambda _: False,
        items=lambda key: [((text,), (center, 300, 90, 42))] if spec.reads[key].parse(text) else [],
    )
    if variant == "two":
        boxes["acknowledge"].append((center - 30, 536, 60, 33))
    if variant == "shift":
        boxes["acknowledge"] = [(center - 30, 536, 60, 33)]
    if variant == "outside":
        boxes["stars"] = [(59, 267, 60, 33)]
    if variant == "extra":
        boxes["unit_name"].append((80, 170, 78, 32))
    if variant in {"two", "extra"}:
        with pytest.raises(Takeover):
            SingleRun._reward(view)
    else:
        assert not SingleRun._reward(view)
