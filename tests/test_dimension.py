"""Public text fixtures for dimension targets. No captures or local models required."""

from types import SimpleNamespace

import msgspec
import pytest

from sw_core.contracts import Screen, Takeover
from sw_core.vision import Reader
from tests.memory import device_for


@pytest.fixture(scope="module")
def spec():
    return device_for().manifest.battle


def reading(spec, scene, values, *, width=1280, boxes=()):
    frame = SimpleNamespace(width=width, boxes=lambda _: boxes)
    reader = Reader(spec, frame)
    reader.kind = lambda: scene
    reader.has = lambda signal: signal in {"DimList", "Fight", "Cleared", "Unchecked"}
    reader.match = lambda key, box=None: spec.reads[key].parse(values.get(key, ""))
    return reader


@pytest.mark.parametrize(
    "target,row,heading,unit",
    [
        ("Dimension", "咆哮的野兽丛林", "咆哮的野兽丛林", "5"),
        ("Awakening", "卡勒赞遗迹 犬神", "卡勒赞遗迹", "2"),
    ],
)
@pytest.mark.parametrize("level", [3, 5, 12])
def test_dimension_stage_evidence(spec, target, row, heading, unit, level):
    floor = f"{level}阶段"
    entries = f"难度级别{level - 1}阶段|已完成|难度级别{level}阶段|已完成"
    values = {
        "dimension_selected_stage": row,
        "dimension_floor": "难度级别 " + floor,
        "dimension_list_rows": entries,
        "unit": unit,
        "full_prepared": heading + " - " + floor,
        "awakening_required": "必须使用觉醒的 [犬神] 魔灵参与战斗。",
        "awakening": "12%",
    }
    screen = reading(spec, "floors", values).read()
    screen.require(target=target, region="Karzhan", floor=floor, cleared=True, price=int(unit), rows=entries)
    ready = reading(spec, "ready", values).read()
    ready.require(target=target, floor=floor)
    assert "awakening" not in ready.fields
    values["dimension_floor"] = f"难度级别{level + 1}阶段"
    with pytest.raises(Takeover, match="InconsistentFloor"):
        reading(spec, "floors", values).read()


@pytest.mark.parametrize("name", ["", "格里芬", "战斗之熊"])
def test_awakening_requires_exact_monster_in_each_view(spec, name):
    values = {
        "dimension_selected_stage": "卡勒赞遗迹" + name,
        "unit": "2",
        "dimension_floor": "难度级别4阶段",
        "full_prepared": "卡勒赞遗迹-4阶段",
        "prepared": "卡勒赞遗迹犬神-4阶段",
        "awakening_required": f"必须使用觉醒的 [{name}] 魔灵参与战斗。" if name else "",
    }
    for kind in ("floors", "ready"):
        assert "target" not in reading(spec, kind, values).read().fields


@pytest.mark.parametrize("width", [1280, 1680])
def test_awakening_row_must_be_unique_and_in_the_stage_column(spec, width):
    target = spec.targets["Awakening"]
    values = {target.row_read: "卡勒赞遗迹 犬神"}
    box = (width // 2 - 255, 378, 68, 40)
    assert reading(spec, "floors", values, width=width, boxes=[box]).selectable(target)
    for boxes in ([], [box, box], [(width // 2 + 80, 378, 68, 40)]):
        assert not reading(spec, "floors", values, width=width, boxes=boxes).selectable(target)
    values[target.row_read] = "犬神"
    assert not reading(spec, "floors", values, width=width, boxes=[box]).selectable(target)


def test_raid_card_has_no_battle_route_or_fallback_stage(spec):
    target = spec.targets["DimensionRaid"]
    assert target.observation_only and not (target.region or target.select)
    assert spec.signals["StageDimensionRaid"] not in {step.control for step in spec.commands.values()}
    values = {"prepared": "次元突袭-4阶段", "full_prepared": "次元突袭-4阶段"}
    assert "target" not in reading(spec, "ready", values).read().fields
    dev = device_for()
    with pytest.raises(Takeover, match="ObservationOnlyTarget"):
        dev.farm_port.act("prepare", Screen("panel", {"pool": "normal"}), target="DimensionRaid")
    assert dev.driver.inputs == []
    bad = msgspec.structs.replace(target, region="Karzhan")
    altered = msgspec.structs.replace(spec, targets=spec.targets | {"DimensionRaid": bad})
    with pytest.raises(ValueError, match="Read-only"):
        altered.validate(set(dev.runtime.resource.node_list))


@pytest.mark.parametrize("first,last", [(5, 4), (4, 4), (1, 5)])
def test_dimension_stage_order_is_not_an_end_marker(spec, first, last):
    values = {
        "dimension_selected_stage": "咆哮的野兽丛林",
        "unit": "5",
        "dimension_floor": f"难度级别{last}阶段",
        "dimension_list_rows": f"难度级别{first}阶段|已完成|难度级别{last}阶段|已完成",
    }
    with pytest.raises(Takeover, match="InconsistentFloor"):
        reading(spec, "floors", values).read()
