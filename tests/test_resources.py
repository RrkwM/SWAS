"""Regression checks for the data boundary, independent of visual sample coverage."""

import ast
import json
import re
import shutil
from pathlib import Path

import pytest

from sw_core.contracts import Takeover, UnknownPage
from sw_core.navigation import NavService
from sw_core.resources import BUNDLE
from tests.memory import device_for, scene
from tools.check_pipeline import verify

ROOT = Path(__file__).resolve().parents[1]


def resource_names():
    return {key for file in (BUNDLE / "pipeline").rglob("*.json") for key in json.loads(file.read_bytes())}


def assert_data_boundary(source, filename, names, pages):
    # Fold compile-time string joins as well as looking at literal tokens. Ignore docstrings.
    tree = ast.parse(source, filename=filename)
    docstrings = {
        id(item.body[0].value)
        for item in ast.walk(tree)
        if isinstance(item, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and item.body
        and isinstance(item.body[0], ast.Expr)
        and ast.get_docstring(item) is not None
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "re"
            and node.args
            and isinstance(node.args[0], (ast.Constant, ast.JoinedStr))
        ):
            raise AssertionError((filename, node.lineno, "embedded pattern"))
        if isinstance(node, ast.keyword) and node.arg in names | pages:
            raise AssertionError((filename, node.lineno, "embedded identifier"))
        if isinstance(node, ast.Dict) and any(
            isinstance(key, ast.Constant) and key.value in {"expected", "replace"} for key in node.keys
        ):
            raise AssertionError((filename, node.lineno, "embedded OCR rule"))
        # A single semantic page key is legitimate for a task requesting navigation.
        # An embedded adjacency table is not. Compile-time dict keys count too.
        if isinstance(node, (ast.Dict, ast.List, ast.Set, ast.Tuple)):
            literals = {
                item.value
                for item in ast.walk(node)
                if isinstance(item, ast.Constant) and isinstance(item.value, str)
            }
            assert not literals & pages, (filename, node.lineno, "embedded page table")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            tokens = set(re.findall(r"[a-zA-Z0-9_]+", node.value))
            assert not (tokens & names or node.value in names), (filename, node.lineno, "Pipeline literal")
            assert not re.search(r"[\u3400-\u9fff]", node.value), (filename, node.lineno, "localized text")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            if isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant):
                if isinstance(node.left.value, str) and isinstance(node.right.value, str):
                    assert node.left.value + node.right.value not in names, (
                        filename,
                        node.lineno,
                        "joined identifier",
                    )
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) in {
            "post_task",
            "run",
            "override_next",
        }:
            entries = list(node.args[:1]) + [
                arg.value for arg in node.keywords if arg.arg in {"entry", "name"}
            ]
            for entry in entries:
                assert not isinstance(entry, (ast.Constant, ast.JoinedStr)), (
                    filename,
                    node.lineno,
                    "literal entry",
                )
        if isinstance(node, ast.Compare) and any(
            isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value.startswith("[JumpBack]")
            and n.value != "[JumpBack]"
            for n in ast.walk(node)
        ):
            raise AssertionError((filename, node.lineno, "single-target exception"))


def test_architecture_boundary():
    names = resource_names()
    pages = set(json.loads((BUNDLE / "manifest/hub.json").read_bytes())["pages"])
    files = [
        *(ROOT / "sw_core").rglob("*.py"),
        *(ROOT / "module").rglob("*.py"),
        ROOT / "tools/check_pipeline.py",
    ]
    for file in files:
        if file.is_relative_to(ROOT / "module/config"):
            continue
        assert_data_boundary(file.read_bytes(), str(file), names, pages)


@pytest.mark.parametrize(
    "fragment",
    [
        "entries={'SyntheticA','SyntheticB'}",
        "override=('SyntheticA',)",
        "graph={'from':{'to':'SyntheticB'}}",
        "edges={'landing':['field']}",
        "edges=dict(landing='field')",
        "rule={'expected':['Special pack']}",
        "if (node,key,dest)==('SyntheticA','next','[JumpBack]SyntheticB'): pass",
        "if step == '[JumpBack]FuturePromo': pass",
        "key='Synthetic'+'B'",
        "text='\\u793c\\u5305'",
        "engine.post_task('future-entry')",
        "engine.post_task(entry='future-entry')",
        "value=re.fullmatch('^coded$', text)",
    ],
)
def test_boundary_rejects_literals(fragment):
    with pytest.raises(AssertionError):
        assert_data_boundary(fragment, "example", {"SyntheticA", "SyntheticB"}, {"landing", "field"})


def write_json(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data), encoding="utf8")


def copy_bundle(tmp_path):
    return shutil.copytree(BUNDLE, tmp_path / "bundle")


def test_rename_every_node_and_route(tmp_path):
    # Execute actual Maa after renaming every symbol, including the recovery target and guards.
    root = copy_bundle(tmp_path)
    rename = {old: f"R{i}" for i, old in enumerate(sorted(resource_names()))}
    rename.update(home="base", map="field")

    def rewrite(obj):
        if isinstance(obj, dict):
            return {rewrite(k): rewrite(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [rewrite(item) for item in obj]
        if isinstance(obj, str):
            if obj.startswith("[JumpBack]"):
                return "[JumpBack]" + rename[obj.removeprefix("[JumpBack]")]
            return rename.get(obj, obj)
        return obj

    for path in [
        root / "manifest.json",
        *(root / "manifest").rglob("*.json"),
        *(root / "pipeline").rglob("*.json"),
    ]:
        write_json(path, rewrite(json.loads(path.read_bytes())))
    verify(root)
    dev = device_for(
        scene("Island"),
        scene("Offer"),
        scene("Island"),
        scene("Island"),
        scene("Island"),
        scene("World"),
        bundle=root,
    )
    assert NavService(dev).go("field") == "field"
    assert len(dev.driver.inputs) == 2
    dev.driver.frames.clear()
    dev.driver.frames.append(scene("Offer"))
    dev.driver.inputs.clear()
    dev.handle_common_popups = False
    with pytest.raises(Takeover, match="PipelineStopped"):
        NavService(dev).go("base")
    with pytest.raises(Takeover, match="InvalidEntry"):
        dev.run("Locate", {"Island"})
    assert not dev.driver.inputs
    from tests.test_battle import guarded_action

    guarded_action(dev, 1680)


@pytest.mark.parametrize(
    "case",
    [
        "foreign_domain",
        "public_target",
        "unknown_page",
        "wrong_source",
        "indirect_target",
        "unverified_terminal",
        "missing_input",
        "recursive_entry",
        "wrong_role",
        "bad_band",
        "duplicate",
        "unbounded",
        "max_guard",
        "missing_role",
        "disabled_barrier",
        "exhausted_stop",
        "misclassified_task",
        "misclassified_startup",
        "guard_order",
        "missing_barrier",
    ],
)
def test_invalid_contract(tmp_path, case):
    root = copy_bundle(tmp_path)
    spec = json.loads((root / "manifest/hub.json").read_bytes())
    file = root / "pipeline/hub/recovery.json"
    data = json.loads(file.read_bytes())
    if case == "foreign_domain":
        write_json(root / "pipeline/foreign/extra.json", {"LateOffer": data.pop("LateOffer")})
    if case == "public_target":
        data["IslandFirst"]["next"][-2] = "[JumpBack]Locate"
    if case == "unknown_page":
        spec["public_entries"]["OpenWorld"]["target"] = "missing"
    if case == "wrong_source":
        spec["public_entries"]["OpenWorld"]["source"] = "portal"
    if case == "indirect_target":
        spec["public_entries"]["BackToIsland"]["target"] = "routes"
    if case == "unverified_terminal":
        spec["pages"]["home"] = "Unrecognized"
    if case == "missing_input":
        spec["interference"]["common"]["actions"]["Bogus"] = "dismiss"
    if case == "max_guard":
        data["BlockStacked"]["max_hit"] = 0
    if case == "missing_role":
        del spec["interference"]["common"]["actions"]["DismissOffer"]
    if case == "disabled_barrier":
        data["BlockOverlay"]["enabled"] = False
    if case == "exhausted_stop":
        data["Blocked"]["max_hit"] = 1
    if case.startswith("misclassified_"):
        del spec["interference"]["common"]["actions"]["DismissOffer"]
        spec["primary_inputs"]["DismissOffer"] = case.split("_")[-1]
    if case == "guard_order":
        data["CancelPlatform"]["next"].remove("BlockStacked")
    if case == "missing_barrier":
        data["Locate"]["next"].remove("BlockOverlay")
    if case == "recursive_entry":
        data["LateOffer"]["next"].append("Locate")
    if case == "wrong_role":
        data["IslandFirst"]["next"][-2] = "[JumpBack]DismissOffer"
    if case == "bad_band":
        data["Title"]["roi"] = [530, 67, 302, 81]
    if case == "duplicate":
        write_json(root / "pipeline/nested/more/copied.json", {"Title": data["Title"]})
    if case == "unbounded":
        defaults = root / "default_pipeline.json"
        obj = json.loads(defaults.read_bytes())
        obj["Default"]["timeout"] = -1
        write_json(defaults, obj)
    write_json(file, data)
    write_json(root / "manifest/hub.json", spec)
    with pytest.raises(ValueError):
        verify(root)
    if case in {
        "missing_role",
        "disabled_barrier",
        "exhausted_stop",
        "misclassified_task",
        "misclassified_startup",
        "guard_order",
        "missing_barrier",
    }:
        with pytest.raises(Takeover, match="InvalidManifest"):
            device_for(scene("Offer"), bundle=root, handle_common_popups=False)


def test_nested_typed_algorithms_and_swipe(tmp_path):
    root = copy_bundle(tmp_path)
    spec = json.loads((root / "manifest/hub.json").read_bytes())
    spec["primary_inputs"]["DragPanel"] = "task"
    write_json(root / "manifest/hub.json", spec)
    # Replace one promotion matcher with a local OCR rule. No OCR model is loaded by this static test.
    file = root / "pipeline/hub/zh_cn/offer_signals.json"
    data = json.loads(file.read_bytes())
    data["OfferSelection"] = {"recognition": "OCR", "expected": ["PROMO"], "roi": [0, 40, 0, 95]}
    write_json(file, data)
    (root / "image/zh_cn/offer_alt.png").unlink()
    inventory = tmp_path / "index.json"
    hashes = json.loads((ROOT / "tools/ui_templates.json").read_bytes())
    hashes.pop("zh_cn/offer_alt.png")
    write_json(inventory, hashes)
    write_json(
        root / "pipeline/extra/another/controls.json",
        {
            "DragPanel": {
                "recognition": {
                    "type": "ColorMatch",
                    "param": {"lower": [0, 1, 2], "upper": [9, 8, 7], "roi": [12, 34, 100, 120]},
                },
                "action": {
                    "type": "Swipe",
                    "param": {"begin": True, "end": True, "end_offset": [0, 206, 0, 0], "duration": 320},
                },
                "max_hit": 1,
                "next": ["TextEvidence"],
            },
            "TextEvidence": {
                "recognition": {"type": "OCR", "param": {"expected": ["OK"], "roi": [35, 52, 130, 42]}}
            },
        },
    )
    nodes = verify(root, inventory)
    assert nodes["DragPanel"]["action"] == "Swipe"
    assert nodes["TextEvidence"]["recognition"] == "OCR"


def test_removed_edge_is_not_available_by_fallback(tmp_path):
    root = copy_bundle(tmp_path)
    spec = json.loads((root / "manifest/hub.json").read_bytes())
    del spec["public_entries"]["OpenWorld"]
    write_json(root / "manifest/hub.json", spec)
    verify(root)
    dev = device_for(scene("Island"), bundle=root)
    with pytest.raises(UnknownPage, match="Unreachable"):
        NavService(dev).go("map")
    with pytest.raises(Takeover, match="InvalidEntry"):
        dev.run("OpenWorld", {"World"})
    assert not dev.driver.inputs


def test_task_cannot_bypass_local_stop(tmp_path):
    root = copy_bundle(tmp_path)
    file = root / "pipeline/farm/battle.json"
    nodes = json.loads(file.read_bytes())
    battle = json.loads((root / "manifest/farm.json").read_bytes())["battle"]
    entry = battle["commands"]["start"]["entry"]
    nodes[entry]["next"].remove(battle["local_stops"][0])
    write_json(file, nodes)
    with pytest.raises(ValueError, match="task action route"):
        verify(root)
    with pytest.raises(Takeover, match="InvalidManifest"):
        device_for(bundle=root)


def test_region_inputs_derive_from_localized_definition(tmp_path):
    root = copy_bundle(tmp_path)
    language = root / "manifest/zh_cn/farm.json"
    fragment = json.loads(language.read_bytes())
    selector = next(iter(fragment["battle"]["regions"].values()))
    selector["expected"] = ["^NewArea$"]
    write_json(language, fragment)
    device = device_for(bundle=root)
    spec = device.manifest.battle
    rules = spec.region_rules()
    assert len(rules) >= 2
    for key in rules:
        data = device.runtime.resource.get_node_data(key)["recognition"]["param"]
        assert data["expected"] == selector["expected"]


@pytest.mark.parametrize("case", ["duplicate", "outside", "unmarked", "truncated", "absolute"])
def test_reject_invalid_farm_resource_changes(tmp_path, case):
    root = copy_bundle(tmp_path)
    index = root / "manifest.json"
    spec = json.loads((root / "manifest/farm.json").read_bytes())
    if case in ("duplicate", "outside"):
        data = json.loads(index.read_bytes())
        data["parts"].append(data["parts"][0] if case == "duplicate" else "../manifest.json")
        write_json(index, data)
    elif case == "unmarked":
        language = root / "manifest/zh_cn/farm.json"
        fragment = json.loads(language.read_bytes())
        fragment["battle"]["ocr"].popitem()
        write_json(language, fragment)
    elif case == "truncated":
        file = root / "pipeline/farm/zh_cn/ocr.json"
        nodes = json.loads(file.read_bytes())
        nodes[spec["vertical_lists"][0]]["roi"] = [230, 190, 504, 150]
        write_json(file, nodes)
    else:
        file = root / "pipeline/farm/battle.json"
        nodes = json.loads(file.read_bytes())
        action = next(n for n in nodes.values() if n.get("action") == "Swipe")
        action["end"] = [185, 515]
        write_json(file, nodes)
    with pytest.raises(ValueError):
        verify(root)
