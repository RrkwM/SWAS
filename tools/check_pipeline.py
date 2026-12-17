"""DEV-ONLY (excluded from release packages). Validate locally against the upstream v6 schema and SWAS rules."""

import hashlib
import json
import sys
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from sw_core.resources import BUNDLE, INPUTS, PASSIVE, Manifest, localized, unique  # noqa: E402

SCHEMA = ROOT / "tools/schema/maafw-v6"


def _schema_id():
    hashes = json.loads((ROOT / "toolchain.lock.json").read_bytes())["maafw"]["schema_sha256"]
    for file, sha in hashes.items():
        if hashlib.sha256((SCHEMA / file).read_bytes()).hexdigest() != sha:
            raise ValueError(f"Schema digest mismatch: {file}")
    return tuple(sorted(hashes.items()))


def validator():
    return _validator(_schema_id())[0]


@lru_cache(maxsize=2)
def _validator(locked_files):
    registry = Registry()
    for filename, _ in locked_files:
        if not filename.startswith("custom."):
            continue
        file = SCHEMA / filename
        registry = registry.with_resource(
            file.as_uri(), Resource.from_contents(json.loads(file.read_bytes()))
        )
    main = SCHEMA / "pipeline.schema.json"
    schema = json.loads(main.read_bytes())
    schema["$id"] = main.as_uri()
    checker = Draft202012Validator(schema, registry=registry)

    @lru_cache(maxsize=128)
    def validate(raw):
        # Shared only by repeated mutation tests in this process. Both the
        # exact file bytes and the checked upstream schema identify the result.
        checker.validate(json.loads(raw, object_pairs_hook=unique))

    return checker, validate


LEAVES = {"TemplateMatch", "ColorMatch", "OCR"}
JUMP = "[JumpBack]"


def normalize(node):
    """Convert the schema's typed forms to a uniform view for structural checks."""
    data = dict(node)
    for key in ("recognition", "action"):
        value = data.get(key)
        if isinstance(value, dict):
            params = value.get("param", {})
            if params.keys() & data.keys():
                raise ValueError("Conflicting algorithm arguments")
            data.update(params)
            data[key] = value["type"]
    for key in ("next", "template"):
        if key in data and isinstance(data[key], str):
            data[key] = [data[key]]
    return data


def check_roi(name, node, bands, lists):
    if "roi_offset" in node:
        raise ValueError(f"{name}: unreviewed ROI offset")
    roi = node.get("roi")
    if not isinstance(roi, list) or len(roi) != 4 or not all(type(x) is int for x in roi):
        raise ValueError(f"{name}: explicit ROI required")
    x, y, width, height = roi
    if name in lists:
        if not (
            0 < x
            and 0 < width <= 640
            and x + width <= 1280
            and 360 <= height <= 510
            and 0 < y <= 720 - height
        ):
            raise ValueError(f"{name}: invalid vertical panel")
    elif name in bands:
        # Maa extends zero width to the screen edge. Only shallow horizontal bands
        # are allowed to do this and only for declared centered UI.
        if x != 0 or width != 0 or not 0 < height <= 180 or not 0 <= y <= 720 - height:
            raise ValueError(f"{name}: invalid centered band")
    elif width <= 0 or height <= 0 or (width >= 720 and height >= 720):
        raise ValueError(f"{name}: unbounded ROI")


def check_recognition(name, nodes, seen, guard=None):
    if name not in nodes or name in seen:
        raise ValueError(f"{name}: invalid recognition reference")
    node = nodes[name]
    kind = node.get("recognition")
    if kind in LEAVES:
        required = {"TemplateMatch": ("template",), "ColorMatch": ("lower", "upper"), "OCR": ("expected",)}
        if not all(node.get(field) for field in required[kind]):
            raise ValueError(f"{name}: input requires positive recognition evidence")
        return
    refs = node.get({"And": "all_of", "Or": "any_of"}.get(kind, ""))
    if not refs or not all(isinstance(ref, str) for ref in refs):
        raise ValueError(f"{name}: unguarded recognition")
    for ref in refs:
        if ref == guard and len(refs) >= 3 and refs[-1] == guard and kind == "And" and not seen:
            continue
        check_recognition(ref, nodes, seen | {name})


def check_local(source, target, nodes, spec, domains, seen):
    if target in seen or target in spec.public_entries or domains[target] != domains[source]:
        raise ValueError(f"{source}: nonlocal or cyclic recovery")
    if seen and nodes[target].get("action") in INPUTS:
        raise ValueError(f"{source}: recovery chains another action")
    for child in nodes[target].get("next", []):
        if not isinstance(child, str) or child not in nodes:
            raise ValueError(f"{source}: invalid local recovery path")
        check_local(source, child, nodes, spec, domains, seen | {target})


def check_node(name, node, nodes, spec, domains):
    if any(key.endswith("wait_freezes") for key in node):
        raise ValueError(f"{name}: unsupported wait")
    if not node or set(node) & {"interrupt", "is_sub", "anchor", "attach", "on_error", "repeat", "inverse"}:
        raise ValueError(f"{name}: unexpected flow")
    if node.get("timeout", 0) < 0:
        raise ValueError(f"{name}: unbounded timeout")
    kind = node.get("recognition", "DirectHit")
    if kind in LEAVES:
        check_roi(name, node, spec.center_bands, spec.vertical_lists)
    elif kind == "Custom" and name == spec.battle.guard:
        if node != {"recognition": "Custom", "custom_recognition": "VerifyObservation"}:
            raise ValueError("Invalid observation guard")
    elif kind not in {"DirectHit", "And", "Or"}:
        raise ValueError(f"{name}: unreviewed recognition")
    action = node.get("action", "DoNothing")
    if action == "StopTask" and (node.get("enabled") is False or "max_hit" in node):
        raise ValueError(f"{name}: stop guard may not be disabled or exhausted")
    if action not in INPUTS | PASSIVE:
        raise ValueError(f"{name}: unexpected input")
    if action in INPUTS:
        if node.get("max_hit") != 1 or not node.get("next") or "target" in node:
            raise ValueError(f"{name}: input lacks guard or destination")
        if "target_offset" in node and (
            action != "Click"
            or spec.primary_inputs.get(name) != "task"
            or not any(nodes[c.entry]["next"][-1] == name and c.offset for _, c in spec.bindings())
        ):
            raise ValueError("Unbound offset")
        if action == "Swipe":
            begin = node.get("begin_offset", [0] * 4)
            end = node.get("end_offset")
            if node.get("begin", True) is not True or node.get("end") is not True or not end:
                raise ValueError(f"{name}: swipe requires a relative endpoint")
            for offset in (begin, end):
                if len(offset) != 4 or not all(type(n) is int for n in offset) or offset[2:] != [0, 0]:
                    raise ValueError("Invalid swipe offset")
            dx, dy = end[0] - begin[0], end[1] - begin[1]
            if max(map(abs, begin)) > 200 or bool(dx) == bool(dy) or max(abs(dx), abs(dy)) > 520:
                raise ValueError("Unsafe swipe displacement")
        check_recognition(name, nodes, set(), spec.battle.guard)
    actions = {k: role for group in spec.interference.values() for k, role in group.actions.items()}
    for step in node.get("next", []):
        if not isinstance(step, str) or (target := step.removeprefix(JUMP)) not in nodes:
            raise ValueError(f"{name}: invalid transition")
        role = actions.get(target)
        if step.startswith(JUMP):
            if role != "local_recovery":
                raise ValueError(f"{name}: unauthorized recovery")
            check_local(name, target, nodes, spec, domains, set())
        elif role == "local_recovery":
            raise ValueError(f"{name}: local recovery requires JumpBack")
    for key in ("all_of", "any_of"):
        for dest in node.get(key, []):
            if not isinstance(dest, str) or dest not in nodes:
                raise ValueError(f"{name}: missing recognition reference")


def check_route(name, entry, spec, nodes):
    """Verify a normal path without using optional popup handling to prove reachability."""
    source, target = spec.pages[entry.source], spec.pages[entry.target]
    seen = set()
    todo = [(name, False)]
    while todo:
        current, moved = todo.pop()
        node = nodes[current]
        if (current, moved) in seen or node.get("enabled") is False or node.get("action") == "StopTask":
            continue
        seen.add((current, moved))
        if node.get("action") in INPUTS:
            if spec.primary_inputs.get(current) != "navigation":
                continue
            if not moved and source not in node.get("all_of", []):
                raise ValueError(f"{name}: missing source check")
            moved = True
        todo.extend((dest, moved) for dest in node.get("next", []) if not dest.startswith(JUMP))
    if (target, True) not in seen:
        raise ValueError(f"{name}: missing destination proof")


def check_manifest(spec, nodes, domains):
    for workflow in spec.workflows():
        domain = {domains[c.entry] for c in workflow.commands.values()}
        ocr = {k for k, v in nodes.items() if v.get("recognition") == "OCR" and domains[k] in domain}
        if ocr != workflow.ocr.keys():
            raise ValueError("Missing OCR calibration status")
    for name in spec.vertical_lists:
        if nodes[name].get("recognition") not in LEAVES:
            raise ValueError("Invalid list recognition")
    for terminal in spec.pages.values():
        if nodes[terminal].get("next") or nodes[terminal].get("action", "DoNothing") != "DoNothing":
            raise ValueError("Page terminal must be passive")
        check_recognition(terminal, nodes, set())
    for name in spec.center_bands:
        if nodes[name].get("recognition") not in LEAVES:
            raise ValueError(f"{name}: centered band requires visual recognition")
    for group in spec.interference.values():
        for guard in (group.guard, group.barrier):
            check_recognition(guard, nodes, set())
    for name, node in nodes.items():
        check_node(name, node, nodes, spec, domains)
    links = {key: [dest.removeprefix(JUMP) for dest in node.get("next", [])] for key, node in nodes.items()}
    stops = {key for key, node in nodes.items() if node.get("action") == "StopTask"}
    spec.validate_flow(links, stops)
    spec.validate_domains(domains, links, nodes)
    spec.overlay_rules(nodes)
    for guard in {g for w in spec.workflows() for g in w.local_stops} | set(spec.mandatory_stops):
        check_recognition(guard, nodes, set())
    for scene in {s for w in spec.workflows() for s in w.scenes.values()}:
        if links[scene] or nodes[scene].get("action", "DoNothing") != "DoNothing":
            raise ValueError("Nonpassive screen")
        check_recognition(scene, nodes, set())
    for name, control, source, offset in spec.guarded_inputs(links):
        action = nodes[name]
        if (
            action.get("all_of") != [control, source, spec.battle.guard]
            or action.get("box_index", 0) != 0
            or tuple(action.get("target_offset", [])) != (offset or ())
            or (offset and nodes[control].get("recognition") != "OCR")
        ):
            raise ValueError("Missing action evidence")
    for _, cmd in spec.bindings():
        if (tail := cmd.confirmation) and nodes[tail.input].get("action") != "Click":
            raise ValueError("Confirmation requires a click")
    for name, entry in spec.public_entries.items():
        if entry.role == "edge":
            check_route(name, entry, spec, nodes)


def verify(bundle=BUNDLE, inventory=ROOT / "tools/ui_templates.json"):
    _, validate = _validator(_schema_id())
    raw = (bundle / "default_pipeline.json").read_bytes()
    validate(raw)
    defaults = json.loads(raw, object_pairs_hook=unique)
    if (
        set(defaults) != {"Default"}
        or set(defaults["Default"]) != {"rate_limit", "pre_delay", "post_delay", "timeout"}
        or defaults["Default"]["timeout"] < 0
    ):
        raise ValueError("Unexpected defaults")
    nodes, domains = {}, {}
    pipeline = bundle / "pipeline"
    for path in sorted(pipeline.rglob("*.json")):
        raw = path.read_bytes()
        validate(raw)
        data = json.loads(raw, object_pairs_hook=unique)
        if nodes.keys() & data.keys():
            raise ValueError("Duplicate node")
        parts = path.relative_to(pipeline).parts
        for name, node in data.items():
            domains[name] = parts[0] if len(parts) > 1 else ""
            nodes[name] = normalize(node)
            if nodes[name].get("recognition") == "OCR" and (
                len(parts) < 3 or not localized(Path(*parts[1:]))
            ):
                raise ValueError("OCR pipeline requires a locale")
    inputs = {name for name, node in nodes.items() if node.get("action") in INPUTS}
    spec = Manifest.load(bundle, set(nodes), inputs)
    check_manifest(spec, nodes, domains)
    templates = {file for node in nodes.values() for file in node.get("template", [])}
    approved = json.loads(inventory.read_bytes(), object_pairs_hook=unique)
    actual = {
        p.relative_to(bundle / "image").as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (bundle / "image").rglob("*")
        if p.is_file()
    }
    if templates != approved.keys() or actual != approved:
        raise ValueError("Missing, unreviewed or changed public template")
    print(f"v6.0.0 schema + SWAS checks: {len(nodes)} nodes, {len(templates)} templates")
    return nodes


if __name__ == "__main__":
    verify()
