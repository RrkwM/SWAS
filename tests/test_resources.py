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
    re_modules = {"re"}
    aliases = set()
    for statement in ast.walk(tree):
        if isinstance(statement, ast.Import):
            re_modules.update(a.asname or a.name for a in statement.names if a.name == "re")
        if isinstance(statement, ast.ImportFrom) and statement.module == "re":
            aliases.update(a.asname or a.name for a in statement.names)

    def literal(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return n.value
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            left, right = literal(n.left), literal(n.right)
            if left is not None and right is not None:
                return left + right
        if isinstance(n, ast.JoinedStr):
            parts = []
            for part in n.values:
                if isinstance(part, ast.FormattedValue):
                    if part.conversion != -1 or part.format_spec:
                        return None
                    part = part.value
                text = literal(part)
                if text is None:
                    return None
                parts.append(text)
            return "".join(parts)
        return None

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
            and (
                (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in re_modules
                )
                or (isinstance(node.func, ast.Name) and node.func.id in aliases)
            )
            and any(
                literal(n) is not None or isinstance(n, ast.JoinedStr)
                for n in list(node.args[:1]) + [a.value for a in node.keywords if a.arg == "pattern"]
            )
        ):
            raise AssertionError((filename, node.lineno, "embedded pattern"))
        if isinstance(node, ast.keyword) and node.arg in names | pages:
            raise AssertionError((filename, node.lineno, "embedded identifier"))
        if isinstance(node, ast.Dict) and any(literal(key) in {"expected", "replace"} for key in node.keys):
            raise AssertionError((filename, node.lineno, "embedded OCR rule"))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
            for kw in node.keywords:
                if kw.arg in {"expected", "replace"} and any(
                    isinstance(n, ast.Constant) for n in ast.walk(kw.value)
                ):
                    raise AssertionError((filename, node.lineno, "embedded OCR rule"))
        if isinstance(node, (ast.BoolOp, ast.Compare)):
            assert len({literal(n) for n in ast.walk(node)} & pages) < 2, (
                filename,
                node.lineno,
                "embedded route",
            )
        # A single semantic page key is legitimate for a task requesting navigation.
        # An embedded adjacency table is not. Compile-time dict keys count too.
        if isinstance(node, (ast.Dict, ast.List, ast.Set, ast.Tuple)):
            literals = {literal(item) for item in ast.walk(node)}
            assert not literals & pages, (filename, node.lineno, "embedded page table")
        value = literal(node)
        if value is not None and id(node) not in docstrings:
            tokens = set(re.findall(r"[a-zA-Z0-9_]+", value))
            assert not (tokens & names or value in names), (filename, node.lineno, "Pipeline literal")
            assert not re.search(r"[\u3400-\u9fff]", value), (filename, node.lineno, "localized text")
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) in {
            "post_task",
            "run",
            "override_next",
        }:
            entries = list(node.args[:1]) + [
                arg.value for arg in node.keywords if arg.arg in {"entry", "name"}
            ]
            for entry in entries:
                assert literal(entry) is None and not isinstance(entry, (ast.Constant, ast.JoinedStr)), (
                    filename,
                    node.lineno,
                    "literal entry",
                )
        if isinstance(node, ast.Compare) and any(
            (value := literal(n)) and value.startswith("[JumpBack]") and value != "[JumpBack]"
            for n in ast.walk(node)
        ):
            raise AssertionError((filename, node.lineno, "single-target exception"))


def test_business_code_does_not_name_scheduler_tasks():
    tasks = {
        node.args[0].value
        for source in (ROOT / "module/tasks").rglob("*.py")
        for node in ast.walk(ast.parse(source.read_bytes()))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "alasio_task"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert tasks
    for file in (ROOT / "sw_core").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_bytes())):
            if isinstance(node, ast.Constant):
                assert node.value not in tasks, (file, node.lineno, "scheduler task in domain code")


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
        "key='Syn'+'thetic'+'B'",
        "rule=dict(expected=['private'])",
        "from re import compile as c; c('private')",
        "import re as engine; engine.compile('private')",
        "if source=='landing' and dest=='field': pass",
        "text='\\u793c\\u5305'",
        "engine.post_task('future-entry')",
        "engine.post_task('future-' + 'entry')",
        "key='[JumpBack]' + 'Synthetic' + 'A'",
        """x=f'Synthetic{"A"}'""",
        "ref={'land'+'ing': 'field'[:2]}",
        "if x == '[JumpBack]' + 'future': pass",
        "rule={'ex'+'pected': 'pattern'}",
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
    for width in (1280, 1680):
        harvest_marker(dev, width)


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
        root / "pipeline/extra/zh_cn/another/controls.json",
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
    selectors = fragment["battle"]["regions"]
    for index, selector in enumerate(selectors.values()):
        selector["expected"] = [f"^NewArea{index}$"]
    write_json(language, fragment)
    device = device_for(bundle=root)
    spec = device.manifest.battle
    rules = spec.region_rules()
    assert len(rules) == 2 * len(selectors) >= 4
    for region_id, selector in selectors.items():
        region = spec.regions[region_id]
        for key in (spec.commands[region.enter].control, spec.signals[region.header]):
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


def harvest_marker(dev, width):
    """Real input on an unmodified foreground flow with every resource symbol renamed."""
    import cv2
    import numpy as np

    from sw_core.foreground import Panel

    frame = scene("Island", width=width)
    x, y = width // 2 + 15, 191
    patch = cv2.imdecode(
        np.frombuffer((BUNDLE / "image/common/harvest/energy.png").read_bytes(), np.uint8), 1
    )
    h, w = patch.shape[:2]
    frame[y : y + h, x : x + w] = patch
    dev.driver.frames.clear()
    dev.driver.frames.append(frame)
    dev.driver.inputs.clear()

    def tap(u, v):
        dev.driver.inputs.append((u, v))
        dev.driver.frames.clear()
        dev.driver.frames.append(scene("Island", width=width))
        return True

    dev.driver.click = tap
    panel = Panel(dev, "harvest", lambda: None)
    assert (
        panel.act("energy", lambda v: v.boxes("energy") == [(x, y, w, h)], restrict=(x, y, w, h)) == "island"
    )
    [(u, v)] = dev.driver.inputs
    assert x <= u < x + w and y <= v < y + h
    assert panel.wait("settle") == "island"


def test_relative_swipes_in_every_activity(tmp_path):
    """Keep shipping actions, guards and offsets. Use a movable patch for their source controls."""
    import cv2
    import numpy as np

    from sw_core.foreground import Panel
    from sw_core.resources import read_manifest

    root = copy_bundle(tmp_path)
    pipelines = {p: json.loads(p.read_bytes()) for p in (root / "pipeline").rglob("*.json")}
    nodes = {key: node for file in pipelines.values() for key, node in file.items()}
    requests = []
    marker = "common/harvest/temple.png"
    patch = cv2.imdecode(np.frombuffer((BUNDLE / "image" / marker).read_bytes(), np.uint8), 1)
    h, w = patch.shape[:2]
    for domain, spec in read_manifest(root)["activities"].items():
        for name, step in spec["commands"].items():
            action = nodes[nodes[step["entry"]]["next"][-1]]
            if action.get("action") != "Swipe":
                continue
            assert len(step["targets"]) == 1 and step["targets"] == [step["source"]]
            requests.append((domain, name, action))
            source = spec["scenes"][step["source"]]
            replace_symbols = {step["control"], source}
            if step.get("overlay"):
                # Preserve the source conjunction and its registered shared symbol.
                replace_symbols.remove(source)
                for child in nodes[source]["all_of"]:
                    replace_symbols.add(nodes[child].get("any_of", [child])[0])
            for symbol in replace_symbols:
                n = nodes[symbol]
                if n.get("recognition") == "ColorMatch":
                    # The same color range can be a live OCR filter for a stop
                    # condition. Move its probe without changing its type or bounds.
                    n.update(roi=[0, 200, 0, 312], count=1, connected=False)
                    continue
                n.clear()
                n.update(
                    recognition="TemplateMatch",
                    template=marker,
                    roi=[0, 200, 0, 312],
                    method=5,
                    threshold=0.94,
                )
    assert len(requests) >= 26
    for path, data in pipelines.items():
        write_json(path, data)
    dev = device_for(bundle=root)
    events = []

    def drag(*event):
        events.append(event)
        return True

    dev.driver.swipe = drag
    for width in (1280, 1680):
        x = width // 2 - w // 2
        for domain, name, action in requests:
            # The pivot can be in either half of the screen. Relocate the fixture
            # so both endpoints are strictly inside the native controller canvas.
            dy = action.get("begin_offset", [0, 0])[1]
            ey = action["end_offset"][1]
            y = min(430, 714 - h - max(0, dy, ey))
            assert y + min(0, dy, ey) >= 5, (domain, name)
            image = np.zeros((720, width, 3), np.uint8)
            image[y : y + h, x : x + w] = patch
            dev.driver.frames.clear()
            dev.driver.frames.append(image)
            p = Panel(dev, domain, lambda: None)
            events.clear()
            try:
                p.act(name, restrict=(x - 5, y - 5, w + 10, h + 10))
            except (UnknownPage, Takeover) as error:
                raise AssertionError((domain, name, width, events)) from error
            [(left, top, right, bottom, duration)] = events
            ox, oy = x + w // 2, y + h // 2
            dx, dy = action.get("begin_offset", [0, 0])[:2]
            ex, ey = action["end_offset"][:2]
            assert (left - ox, top - oy, right - ox, bottom - oy) == (dx, dy, ex, ey), (
                domain,
                name,
                width,
                events,
            )
            assert 0 <= right < width and 0 <= bottom < 720 and duration > 0
    assert not dev.driver.inputs


@pytest.mark.parametrize(
    "case",
    [
        "missing_pending",
        "skip_wait",
        "skip_local",
        "unowned",
        "unstacked",
        "lose_sibling",
        "single_feature",
        "move_offset",
        "undeclared_offset",
        "surface",
        "language",
        "language_fields",
        "foreign_action",
        "foreign_wait",
        "foreign_stop",
        "foreign_control",
        "foreign_signal",
        "foreign_scene",
        "nested_foreign_control",
        "foreign_public_condition",
        "foreign_color_filter",
    ],
)
def test_foreground_domain_mutations_fail_closed(tmp_path, case):
    from sw_core.resources import read_manifest

    root = copy_bundle(tmp_path)
    data = read_manifest(root)
    group = data["interference"]["common"]
    arena = data["activities"]["arena"]
    command = arena["commands"]["againPick"]
    maze = data["activities"]["maze"]
    hub = root / "manifest/hub.json"
    sources = {p: json.loads(p.read_bytes()) for p in (root / "pipeline").rglob("*.json")}
    nodes = {k: v for content in sources.values() for k, v in content.items()}
    if case == "foreign_public_condition":
        nodes["Begin"]["all_of"] = [data["activities"]["boss"]["commands"]["start_three"]["control"]]
    elif case == "foreign_color_filter":
        nodes["ArStrike"]["color_filter"] = "WbSelected1"
    elif case in ("foreign_action", "foreign_wait", "foreign_stop"):
        key = {
            "foreign_action": nodes[command["entry"]]["next"][-1],
            "foreign_wait": arena["waits"]["result"]["entry"],
            "foreign_stop": arena["local_stops"][0],
        }[case]
        source = next(file for file, content in sources.items() if key in content)
        sources[root / "pipeline/maze/moved.json"] = {key: sources[source].pop(key)}
    elif case in ("foreign_control", "foreign_signal", "foreign_scene", "nested_foreign_control"):
        other = data["activities"]["boss"]
        control = other["commands"]["start_three"]["control"]
        path = root / "manifest/arena.json"
        fragment = json.loads(path.read_bytes())
        wf = fragment["activities"]["arena"]
        action = nodes[nodes[command["entry"]]["next"][-1]]
        if case == "foreign_control":
            wf["commands"]["againPick"]["control"] = control
            action["all_of"][0] = control
        elif case == "foreign_signal":
            wf["signals"]["extra"] = control
        elif case == "foreign_scene":
            wf["scenes"]["extra"] = other["scenes"][other["commands"]["start_three"]["source"]]
        else:
            sources[root / "pipeline/arena/proxy.json"] = {
                "ExtraEvidence": {"recognition": "Or", "any_of": [control]}
            }
            wf["commands"]["againPick"]["control"] = "ExtraEvidence"
            action["all_of"][0] = "ExtraEvidence"
        write_json(path, fragment)
    elif case == "missing_pending":
        entry = data["activities"]["mission"]["commands"]["draw"]["entry"]
        nodes[entry]["next"].remove(data["mandatory_stops"][0])
    elif case in ("skip_wait", "skip_local"):
        entry = maze["waits"]["result"]["entry"]
        nodes[entry]["next"].remove(group["barrier"] if case == "skip_wait" else maze["local_stops"][0])
    elif case == "unowned":
        j = json.loads(hub.read_bytes())
        del j["interference"]["common"]["owned"][arena["scenes"]["again"]]
        write_json(hub, j)
    elif case == "unstacked":
        nodes[command["entry"]]["next"].remove(group["guard"])
    elif case == "lose_sibling":
        shared = group["owned"][arena["scenes"]["again"]]
        parent = next(k for k in nodes[group["barrier"]]["any_of"] if shared in nodes[k].get("any_of", []))
        nodes[parent]["any_of"] = [shared]
    elif case == "single_feature":
        node = nodes[arena["scenes"]["again"]]
        node["all_of"] = node["all_of"][:1]
    elif case in ("move_offset", "undeclared_offset"):
        entry = maze["commands"]["choose" if case == "move_offset" else "collect"]["entry"]
        nodes[nodes[entry]["next"][-1]]["target_offset"] = [7, -42, 0, 0]
    elif case == "surface":
        path = root / "manifest/freebies.json"
        j = json.loads(path.read_bytes())
        j["activities"]["freebies"]["surfaces"] = {
            "invalid": {
                "regions": [[-20, 190, 40, 50]],
                "lower": [10] * 3,
                "upper": [15] * 3,
                "coverage": 0.1,
            }
        }
        write_json(path, j)
    elif case == "language":
        path = root / "pipeline/mission/zh_cn/ocr.json"
        sources[path.parent.parent / path.name] = sources.pop(path)
        path.unlink()
    elif case == "language_fields":
        p = root / "manifest/zh_cn/mission.json"
        dst = root / "manifest/mission.json"
        a, b = json.loads(p.read_bytes()), json.loads(dst.read_bytes())
        b["activities"]["mission"]["reads"] = a["activities"]["mission"].pop("reads")
        write_json(p, a)
        write_json(dst, b)
    for path, nodes in sources.items():
        write_json(path, nodes)
    with pytest.raises(ValueError):
        verify(root)
    if case not in {"language", "undeclared_offset"}:
        with pytest.raises(Takeover, match="InvalidManifest"):
            device_for(bundle=root)


def test_shared_overlay_never_hides_sibling_or_unrelated_controls():
    runtime = device_for().runtime
    spec = runtime.manifest
    for workflow, cmd in spec.bindings():
        if not cmd.overlay:
            assert cmd.entry not in runtime.overlay_rules
            continue
        group = spec.interference[cmd.overlay]
        owner = group.owned[workflow.scenes[cmd.source]]

        def children(node):
            data = runtime.resource.get_node_data(node)["recognition"]["param"]
            return set(data.get("any_of", []))

        expected = set()
        for node in children(group.barrier):
            if node == owner:
                continue
            if owner in children(node):
                expected.update(children(node) - {owner})
            else:
                expected.add(node)
        override = runtime.overlay_rules[cmd.entry]
        assert override.keys() == {group.barrier} and group.guard not in override
        assert expected and set(override[group.barrier]["any_of"]) == expected


def test_false_calibration_table_tracks_all_domains():
    from sw_core.resources import read_manifest

    spec = read_manifest(BUNDLE)
    report = "\n".join(
        (ROOT / f"docs/phase{phase}.md")
        .read_text(encoding="utf8")
        .split("## 待校准的识别项", 1)[1]
        .split("\n## ", 1)[0]
        for phase in (3, 4)
    )
    for name, workflow in [*spec["activities"].items(), ("farm", spec["battle"])]:
        (line,) = [row for row in report.splitlines() if row.startswith("| " + name + " |")]
        cols = line.split("|")
        for key, col in zip(("reads", "ocr"), cols[2:4], strict=True):
            expected = {k for k, v in workflow[key].items() if v["calibrated"] is False}
            assert set(re.findall(r"`([^`]+)`", col)) == expected


def test_native_guard_rejects_clipped_region_before_input():
    dev = device_for(scene("Island"))
    step = dev.manifest.activities["harvest"].commands["energy"]
    for region in [(-1, 20, 15, 15), (0, 0, 0, 10), (False, 20, 15, 15), (7, 8, 10.2, 12), (1, 1, 8)]:
        with pytest.raises(Takeover, match="UnverifiedAnchor"):
            dev.runtime.checked(step, lambda _: True, restrict=region)
    assert not dev.driver.inputs


@pytest.mark.parametrize(
    "mutation", ["other", "public", "no_interference", "no_fallback", "weaken", "wrong", "reversed"]
)
def test_only_local_close_job_can_enter_its_bound_confirmation(tmp_path, mutation):
    root = copy_bundle(tmp_path)
    file = root / "pipeline/farm/battle.json"
    fragment = root / "manifest/farm.json"
    data = json.loads(fragment.read_bytes())
    nodes = json.loads(file.read_bytes())
    commands = data["battle"]["commands"]
    step = commands["close_result"]
    tail = step["confirmation"]
    action = nodes[step["entry"]]["next"][-1]
    if mutation == "other":
        nodes[commands["minimize"]["entry"]]["next"].append(tail["input"])
    elif mutation == "public":
        data["public_entries"][tail["input"]] = {"role": "task"}
    elif mutation == "no_interference":
        nodes[action]["next"].pop(0)
    elif mutation == "no_fallback":
        nodes[action]["next"].remove(data["battle"]["local_stops"][0])
    elif mutation == "weaken":
        nodes[tail["input"]]["all_of"].pop()
    elif mutation == "reversed":
        tail["control"] = data["battle"]["signals"]["KeepNo"]
        nodes[tail["input"]]["all_of"][0] = tail["control"]
    else:
        nodes[tail["input"]]["next"] = [data["battle"]["scenes"]["running"]]
    write_json(file, nodes)
    write_json(fragment, data)
    with pytest.raises(ValueError):
        verify(root)
    with pytest.raises(Takeover, match="InvalidManifest"):
        device_for(bundle=root)


def test_inventory_dialogs_target_their_own_button_centers():
    """Quote, capacity, and quality dialogs have different vertical offsets."""
    commands = json.loads((BUNDLE / "manifest/farm.json").read_bytes())["battle"]["commands"]
    nodes = json.loads((BUNDLE / "pipeline/farm/battle.json").read_bytes())
    for key in ("open_bag", "confirm_bag", "confirm_result", "accept_quality", "cancel_quality"):
        command = commands[key]
        click = nodes[nodes[command["entry"]]["next"][-1]]
        assert click["all_of"][0] == command["control"]
        assert click["action"] == "Click" and click["target_method"] == "Center"


@pytest.mark.parametrize(
    "key, area",
    [
        ("unknown", [10, 10, 2]),
        ("badge", [0, 404]),
        ("badge", [True, 20, 2]),
        ("badge", [0, 0, 12]),
        ("badge", [640, 50, 40]),
        ("badge", [0, 360, 100]),
    ],
)
def test_reward_control_bounds_must_be_bound_and_local(tmp_path, key, area):
    root = copy_bundle(tmp_path)
    file = root / "manifest/guild.json"
    data = json.loads(file.read_bytes())
    data["activities"]["guild"]["catalog"]["control_centers"][key] = area
    write_json(file, data)
    with pytest.raises(ValueError, match="control"):
        verify(root)
    with pytest.raises(Takeover, match="InvalidManifest"):
        device_for(bundle=root)


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("domain, key", [("guild", "badge"), ("tower", "menu_hard")])
def test_control_must_stay_in_its_own_column_or_menu_row(width, domain, key):
    from sw_core.foreground import View
    from sw_core.guild_map import centered
    from tests.test_arena import Frame, workflow

    spec = workflow(domain)
    frame = Frame(spec, "test", width)
    dx, y, radius = spec.catalog["control_centers"][key]
    point = frame.box(640 + dx - 28, y - 15)
    frame.set(key, point)
    assert centered(View(spec, frame, ""), key) == point
    x, y, w, h = point
    frame.set(key, (x + radius + 1, y, w, h) if domain == "guild" else (x, y + radius + 1, w, h))
    with pytest.raises(Takeover, match="MisplacedControl"):
        centered(View(spec, frame, ""), key)


@pytest.mark.parametrize(
    "domain, command, signal",
    [
        ("tower", "chooseHard", "menu_hell"),
        ("tower", "enter", "peer"),
        ("tower", "halt", "next"),
        ("tower", "launch", "series"),
        ("tower", "autoRun", "start"),
        ("magic", "cancel", "buy"),
        ("exchange", "cancelmultiple", "purchase"),
        ("craft", "make", "exit"),
        ("guild", "opponents", "second"),
        ("guild", "opponents", "third"),
        ("guild", "dismiss", "attack"),
        ("scout", "back", "launch"),
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_forbidden_control_substitutions(tmp_path, domain, command, signal, nested):
    root = copy_bundle(tmp_path)
    fragment = root / "manifest" / (domain + ".json")
    data = json.loads(fragment.read_bytes())
    workflow = data["activities"][domain]
    assert signal in workflow.get("read_only_signals", []) or command in workflow["control_bindings"]
    step = workflow["commands"][command]
    files = {p: json.loads(p.read_bytes()) for p in (root / "pipeline" / domain).rglob("*.json")}
    nodes = {name: node for group in files.values() for name, node in group.items()}
    # Change both sides of the binding so simple graph equality cannot catch the defect.
    unsafe = workflow["signals"][signal]
    action = nodes[step["entry"]]["next"][-1]
    path = next(k for k, content in files.items() if action in content)
    if nested:
        alias = "CompositeEvidenceForTest"
        files[path][alias] = {"recognition": "Or", "any_of": [step["control"], unsafe]}
        unsafe = alias
    step["control"] = nodes[action]["all_of"][0] = unsafe
    write_json(path, files[path])
    write_json(fragment, data)
    with pytest.raises(ValueError, match="Read-only signal|Mismatched control binding"):
        verify(root)
    with pytest.raises(Takeover, match="InvalidManifest"):
        device_for(bundle=root)
