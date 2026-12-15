"""One resource contract for native jobs, route planning and the offline verifier."""

import json
import re
from pathlib import Path
from typing import Literal

import msgspec

BUNDLE = Path(__file__).resolve().parents[1] / "assets/resource"
INPUTS = frozenset({"Click", "Swipe"})
PASSIVE = frozenset({"DoNothing", "StopTask"})


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return data


def read_manifest(bundle: Path):
    index = json.loads((bundle / "manifest.json").read_bytes(), object_pairs_hook=unique)
    if set(index) != {"version", "parts"} or not isinstance(index["parts"], list):
        raise ValueError("Invalid resource index")
    base = (bundle / "manifest").resolve()
    data = {"version": index["version"]}

    def merge(dest, source):
        for key, value in source.items():
            if key not in dest:
                dest[key] = value
            elif isinstance(value, dict) and isinstance(dest[key], dict):
                merge(dest[key], value)
            elif isinstance(value, list) and isinstance(dest[key], list) and key == "center_bands":
                if set(dest[key]) & set(value):
                    raise ValueError("Duplicate band")
                dest[key].extend(value)
            else:
                raise ValueError("Duplicate manifest definition")

    for path in index["parts"]:
        file = (base / path).resolve()
        if not file.is_relative_to(base) or file.suffix != ".json" or not file.is_file():
            raise ValueError("Invalid resource fragment")
        merge(data, json.loads(file.read_bytes(), object_pairs_hook=unique))
    return data


class Entry(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    role: Literal["position", "observe", "edge", "task"]
    source: str | None = None
    target: str | None = None


class Interference(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    guard: str
    barrier: str
    actions: dict[str, Literal["dismiss", "local_recovery"]]


class Field(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    roi: tuple[int, int, int, int]
    anchor: str
    threshold: float
    only_rec: bool
    pattern: str
    substitutions: list[tuple[str, str]]
    calibrated: bool
    reject: str = ""
    origin: Literal["center", "right"] = "center"
    axis: Literal["horizontal", "vertical"] = "horizontal"

    def parse(self, text: str):
        if self.reject and re.search(self.reject, text):
            return None
        text = "".join(text.split())
        for pattern, sub in self.substitutions:
            text = re.sub(pattern, sub, text)
        return re.fullmatch(self.pattern, text)


class Transition(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    entry: str
    source: str
    control: str
    targets: list[str]


class Target(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    title: str
    loot: str
    pool: Literal["normal", "dimension"]
    region: str
    select: str


class Region(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    enter: str
    switch: str
    header: str
    expected: list[str] | None = None


class Calibration(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    calibrated: bool


class Battle(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    scenes: dict[str, str]
    signals: dict[str, str]
    centered_controls: dict[str, tuple[int, int, int, int]]
    local_stops: list[str]
    reads: dict[str, Field]
    commands: dict[str, Transition]
    targets: dict[str, Target]
    regions: dict[str, Region]
    max_scrolls: int
    ocr: dict[str, Calibration]
    catalog: dict
    guard: str
    secondary: list[str]

    def region_rules(self):
        """Bind the same localized region name to entry and destination."""
        rules = {}
        for region in self.regions.values():
            pair = (self.commands[region.enter].control, self.signals[region.header])
            if not set(pair) & self.ocr.keys():
                continue
            if (
                not region.expected
                or not set(pair) <= self.ocr.keys()
                or set(pair) & rules.keys()
                or any(not pattern or re.fullmatch(pattern, "") for pattern in region.expected)
            ):
                raise ValueError("Missing or ambiguous region selector")
            for node in pair:
                rules[node] = dict(expected=region.expected)
        return rules

    def validate(self, nodes, entries):
        if not 2 <= self.max_scrolls <= 20 or self.ocr.keys() - nodes:
            raise ValueError("Invalid list plan")
        for region in self.regions.values():
            if region.header not in self.signals or {region.enter, region.switch} - self.commands.keys():
                raise ValueError("Invalid region")
        for target in self.targets.values():
            if target.region not in self.regions or target.select not in self.commands or not target.title:
                raise ValueError("Invalid target")
        self.region_rules()
        if set(self.secondary) - self.scenes.keys():
            raise ValueError("Unbound secondary scene")
        refs = {self.guard, *self.scenes.values(), *self.signals.values()}
        for signal, (x, y, w, h) in self.centered_controls.items():
            if signal not in self.signals or not (
                -640 <= x < x + w <= 640 and 0 <= y < y + h <= 720 and w < 320 and h < 160
            ):
                raise ValueError("Invalid control bounds")
        for field in self.reads.values():
            x, y, w, h = field.roi
            if (
                not 0 < field.threshold <= 1
                or not 0 < w < 720
                or not 0 < h <= (510 if field.axis == "vertical" and w <= 340 else 180)
                or abs(x) >= 1280
                or abs(y) >= 720
                or not field.pattern
            ):
                raise ValueError("Invalid field")
            if field.anchor:
                refs.add(field.anchor)
            field.parse("")
        for cmd in self.commands.values():
            if cmd.source not in self.scenes or not cmd.targets or set(cmd.targets) - self.scenes.keys():
                raise ValueError("Unknown screen")
            refs.add(cmd.control)
        if (
            refs - nodes
            or {t.entry for t in self.commands.values()} != entries
            or len(entries) != len(self.commands)
        ):
            raise ValueError("Invalid battle references")


class Manifest(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    version: Literal[1]
    pages: dict[str, str]
    public_entries: dict[str, Entry]
    interference: dict[str, Interference]
    primary_inputs: dict[str, Literal["navigation", "startup", "task"]]
    center_bands: list[str]
    vertical_lists: list[str]
    battle: Battle

    @classmethod
    def load(cls, bundle: Path, nodes: set[str], inputs: set[str]):
        data = read_manifest(bundle)
        spec = msgspec.convert(data, type=cls)
        spec.validate(nodes, inputs)
        return spec

    def entry_for(self, role: str) -> str:
        matches = [name for name, entry in self.public_entries.items() if entry.role == role]
        if len(matches) != 1:
            raise ValueError(f"Expected a single {role} entry")
        return matches[0]

    def validate(self, nodes: set[str], inputs: set[str]):
        self.entry_for("position")
        self.battle.validate(nodes, {n for n, e in self.public_entries.items() if e.role == "task"})
        terminals = set(self.pages.values())
        if not self.pages or len(terminals) != len(self.pages) or "" in self.pages:
            raise ValueError("Page IDs and terminals must be unique")
        reserved = set(self.public_entries)
        if reserved & terminals:
            raise ValueError("Page recognition cannot be a public entry")
        refs = reserved | terminals
        routes = set()
        for entry in self.public_entries.values():
            pair = (entry.source, entry.target)
            if entry.role == "edge":
                if not set(pair) <= self.pages.keys() or pair in routes or entry.source == entry.target:
                    raise ValueError("Invalid or duplicate route")
                routes.add(pair)
            elif pair != (None, None):
                raise ValueError("Only edges have endpoints")
        guards = {k for group in self.interference.values() for k in (group.guard, group.barrier)}
        if guards & (reserved | terminals):
            raise ValueError("Ambiguous guard role")
        refs.update(guards)
        declared = set(self.primary_inputs)
        if declared & (terminals | reserved | guards):
            raise ValueError("Ambiguous primary input")
        refs.update(declared)
        for key, group in self.interference.items():
            if not key or not group.actions or group.actions.keys() & refs:
                raise ValueError("Conflicting interference role")
            refs.update(group.actions)
            declared.update(group.actions)
        if declared != inputs:
            raise ValueError("Every input must have exactly one manifest role")
        refs.update(self.center_bands)
        refs.update(self.vertical_lists)
        if set(self.vertical_lists) & set(self.center_bands):
            raise ValueError("Ambiguous ROI")
        if "" in refs or refs - nodes:
            raise ValueError(f"Unknown manifest nodes: {sorted(refs - nodes)}")

    def validate_flow(self, links: dict[str, list[str]], stops: set[str]):
        """Check the parsed native graph as well as source JSON before accepting input."""
        actions = {name: group.guard for group in self.interference.values() for name in group.actions}
        barriers = {group.barrier for group in self.interference.values()}
        local = set(self.battle.local_stops)
        if not local or not local <= stops or local & barriers:
            raise ValueError("Missing task barriers")
        task_inputs = {}
        for command in self.battle.commands.values():
            successors = links[command.entry]
            if (
                not successors
                or not (barriers | local) <= set(successors[:-1])
                or not set(successors[:-1]) <= stops
                or self.primary_inputs.get(successors[-1]) != "task"
                or links[successors[-1]] != [self.battle.scenes[t] for t in command.targets]
                or successors[-1] in task_inputs
            ):
                raise ValueError("Invalid task action route")
            task_inputs[successors[-1]] = command.entry
        if not barriers | set(actions.values()) <= stops:
            raise ValueError("Interference checks must stop unsafe transitions")
        for source, steps in links.items():
            prior = set()
            for target in steps:
                if self.primary_inputs.get(target) == "task" and task_inputs.get(target) != source:
                    raise ValueError("Unexpected task action")
                if target in actions and actions[target] not in prior:
                    raise ValueError("Missing interference guard")
                if self.primary_inputs.get(target) in {"navigation", "startup"} and not barriers <= prior:
                    raise ValueError("Missing overlay barrier")
                prior.add(target)
        for name, entry in self.public_entries.items():
            if entry.role not in {"observe", "position"}:
                continue
            seen = set()
            todo = [name]
            while todo:
                current = todo.pop()
                if current in seen:
                    continue
                seen.add(current)
                role = self.primary_inputs.get(current)
                if entry.role == "observe" and (role or current in actions):
                    raise ValueError(f"{name}: passive inspection reaches an input")
                if entry.role == "position" and role and role != "startup":
                    raise ValueError(f"{name}: positioning reaches an unrelated input")
                todo.extend(links[current])
            if entry.role == "position" and set(self.pages.values()) - seen:
                raise ValueError(f"{name}: missing page recognition")

    def overrides(self, enabled: bool):
        return (
            {}
            if enabled
            else {
                name: {"enabled": False}
                for category in self.interference.values()
                for name in category.actions
            }
        )
