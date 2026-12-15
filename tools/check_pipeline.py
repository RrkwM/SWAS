"""Validate locally against the upstream v6 schema, then enforce SWAS restrictions."""

import hashlib
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from sw_core.resources import BUNDLE, INPUTS, PASSIVE, Manifest, unique  # noqa: E402

SCHEMA = ROOT / "tools/schema/maafw-v6"


def validator():
    hashes = json.loads((ROOT / "toolchain.lock.json").read_bytes())["maafw"]["schema_sha256"]
    for file, sha in hashes.items():
        if hashlib.sha256((SCHEMA / file).read_bytes()).hexdigest() != sha:
            raise ValueError(f"Schema digest mismatch: {file}")
    registry = Registry()
    for file in SCHEMA.glob("custom.*.json"):
        registry = registry.with_resource(
            file.as_uri(), Resource.from_contents(json.loads(file.read_bytes()))
        )
    main = SCHEMA / "pipeline.schema.json"
    schema = json.loads(main.read_bytes())
    schema["$id"] = main.as_uri()
    return Draft202012Validator(schema, registry=registry)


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


def check_roi(name, node, bands):
    if "roi_offset" in node:
        raise ValueError(f"{name}: unreviewed ROI offset")
    roi = node.get("roi")
    if not isinstance(roi, list) or len(roi) != 4 or not all(type(x) is int for x in roi):
        raise ValueError(f"{name}: explicit ROI required")
    x, y, width, height = roi
    if name in bands:
        # Maa extends zero width to the screen edge. Only shallow horizontal bands
        # are allowed to do this and only for declared centered UI.
        if x != 0 or width != 0 or not 0 < height <= 180 or not 0 <= y <= 720 - height:
            raise ValueError(f"{name}: invalid centered band")
    elif width <= 0 or height <= 0 or (width >= 720 and height >= 720):
        raise ValueError(f"{name}: unbounded ROI")


def check_recognition(name, nodes, seen):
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
        check_roi(name, node, spec.center_bands)
    elif kind not in {"DirectHit", "And", "Or"}:
        raise ValueError(f"{name}: unreviewed recognition")
    action = node.get("action", "DoNothing")
    if action == "StopTask" and (node.get("enabled") is False or "max_hit" in node):
        raise ValueError(f"{name}: stop guard may not be disabled or exhausted")
    if action not in INPUTS | PASSIVE:
        raise ValueError(f"{name}: unexpected input")
    if action in INPUTS:
        if node.get("max_hit") != 1 or not node.get("next") or set(node) & {"target", "target_offset"}:
            raise ValueError(f"{name}: input lacks guard or destination")
        if action == "Swipe" and (
            "end" not in node
            or node.get("begin", True) is not True
            or set(node) & {"begin_offset", "end_offset"}
        ):
            raise ValueError(f"{name}: swipe must start from a match and have a destination")
        check_recognition(name, nodes, set())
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
    for name, entry in spec.public_entries.items():
        if entry.role == "edge":
            check_route(name, entry, spec, nodes)


def verify(bundle=BUNDLE, inventory=ROOT / "tools/ui_templates.json"):
    checker = validator()
    defaults = json.loads((bundle / "default_pipeline.json").read_bytes(), object_pairs_hook=unique)
    checker.validate(defaults)
    if (
        set(defaults) != {"Default"}
        or set(defaults["Default"]) != {"rate_limit", "pre_delay", "post_delay", "timeout"}
        or defaults["Default"]["timeout"] < 0
    ):
        raise ValueError("Unexpected defaults")
    nodes, domains = {}, {}
    pipeline = bundle / "pipeline"
    for path in sorted(pipeline.rglob("*.json")):
        data = json.loads(path.read_bytes(), object_pairs_hook=unique)
        checker.validate(data)
        if nodes.keys() & data.keys():
            raise ValueError("Duplicate node")
        parts = path.relative_to(pipeline).parts
        for name, node in data.items():
            domains[name] = parts[0] if len(parts) > 1 else ""
            nodes[name] = normalize(node)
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
