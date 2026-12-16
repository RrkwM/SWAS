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


def localized(path: Path):
    language, _, territory = path.parts[0].partition("_")
    return all(len(s) == 2 and s.isascii() and s.isalpha() for s in (language, territory))


def _check_neutral(obj):
    if isinstance(obj, dict):
        if {"reads", "ocr", "expected", "pattern", "substitutions", "reject"} & obj.keys():
            raise ValueError("OCR declarations require a locale")
        for key, value in obj.items():
            _check_neutral(key)
            _check_neutral(value)
    elif isinstance(obj, list):
        for item in obj:
            _check_neutral(item)
    elif isinstance(obj, str) and not obj.isascii():
        raise ValueError("Localized value in neutral fragment")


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
            elif (
                isinstance(value, list)
                and isinstance(dest[key], list)
                and key in ("center_bands", "vertical_lists")
            ):
                if set(dest[key]) & set(value):
                    raise ValueError("Duplicate band")
                dest[key].extend(value)
            else:
                raise ValueError("Duplicate manifest definition")

    for path in index["parts"]:
        file = (base / path).resolve()
        if not file.is_relative_to(base) or file.suffix != ".json" or not file.is_file():
            raise ValueError("Invalid resource fragment")
        fragment = json.loads(file.read_bytes(), object_pairs_hook=unique)
        if not localized(file.relative_to(base)):
            _check_neutral(fragment)
        merge(data, fragment)
    return data


def node_domains(bundle: Path):
    """Maa flattens resource symbols. Retain their original ownership at load time."""
    base = bundle / "pipeline"
    domains = {}
    for path in base.rglob("*.json"):
        parts = path.relative_to(base).parts
        for name in json.loads(path.read_bytes(), object_pairs_hook=unique):
            if name in domains:
                raise ValueError("Duplicate node")
            domains[name] = parts[0] if len(parts) > 1 else ""
    return domains


class Entry(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    role: Literal["position", "observe", "edge", "task", "wait"]
    source: str | None = None
    target: str | None = None


class Interference(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    guard: str
    barrier: str
    actions: dict[str, Literal["dismiss", "local_recovery"]]
    owned: dict[str, str] = msgspec.field(default_factory=dict)


class Field(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    roi: tuple[int, int, int, int]
    anchor: str
    threshold: float
    only_rec: bool
    pattern: str
    substitutions: list[tuple[str, str]]
    calibrated: bool
    reject: str = ""
    origin: Literal["center", "right", "left"] = "center"
    axis: Literal["horizontal", "vertical"] = "horizontal"
    require_all: bool = False

    def parse(self, text: str):
        if self.reject and re.search(self.reject, text):
            return None
        text = "".join(text.split())
        for pattern, sub in self.substitutions:
            text = re.sub(pattern, sub, text)
        return re.fullmatch(self.pattern, text)


class Wait(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    entry: str
    targets: list[str]


class Confirmation(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """A single non-entry action reachable only from the originating input."""

    input: str
    source: str
    control: str


class Transition(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    entry: str
    source: str
    control: str
    targets: list[str]
    offset: tuple[int, int, int, int] | None = None
    overlay: str = ""
    confirmation: Confirmation | None = None


class Target(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    title: str
    loot: str
    pool: Literal["normal", "dimension"]
    region: str
    select: str
    level: str = ""
    difficulty: str = ""
    pattern: str = ""
    fight: str = ""
    successor: str = ""
    observation_only: bool = False
    row_read: str = ""


class Region(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    enter: str
    switch: str
    header: str
    expected: list[str] | None = None


class Calibration(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    calibrated: bool


class Surface(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Positive background evidence for unobstructed panel regions, relative to center."""

    regions: list[tuple[int, int, int, int]]
    lower: tuple[int, int, int]
    upper: tuple[int, int, int]
    coverage: float

    def validate(self):
        if (
            not self.regions
            or not 0.9 <= self.coverage < 1
            or any(
                not 0 <= lo <= hi <= 255 or hi - lo > 48
                for lo, hi in zip(self.lower, self.upper, strict=True)
            )
            or any(
                not (-640 <= x < x + w <= 640 and 0 <= y < y + h <= 720 and w <= 800 and h <= 510)
                for x, y, w, h in self.regions
            )
        ):
            raise ValueError("Invalid surface evidence")


class Workflow(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    scenes: dict[str, str]
    signals: dict[str, str]
    local_stops: list[str]
    reads: dict[str, Field]
    commands: dict[str, Transition]
    ocr: dict[str, Calibration]
    catalog: dict
    control_bindings: dict[str, str] = msgspec.field(default_factory=dict)
    read_only_signals: list[str] = msgspec.field(default_factory=list)
    waits: dict[str, Wait] = msgspec.field(default_factory=dict)
    surfaces: dict[str, Surface] = msgspec.field(default_factory=dict)

    def validate(self, nodes):
        if not self.scenes or not self.commands or self.ocr.keys() - nodes:
            raise ValueError("Missing activity bindings")
        refs = {*self.scenes.values(), *self.signals.values()}
        if (
            len(set(self.read_only_signals)) != len(self.read_only_signals)
            or set(self.read_only_signals) - self.signals.keys()
        ):
            raise ValueError("Invalid read-only signal")
        for action, signal in self.control_bindings.items():
            if action not in self.commands or self.commands[action].control != self.signals.get(signal):
                raise ValueError("Mismatched control binding")
        centers = self.catalog.get("control_centers", {})
        if not isinstance(centers, dict) or centers.keys() - self.signals.keys():
            raise ValueError("Unknown relative control")
        for bounds in centers.values():
            if not isinstance(bounds, list) or len(bounds) != 3 or any(type(n) is not int for n in bounds):
                raise ValueError("Invalid control center")
            dx, y, radius = bounds
            if not (0 < radius < 80 and abs(dx) + radius < 640 and radius <= y < 720 - radius):
                raise ValueError("Invalid control radius")
        for area in self.surfaces.values():
            area.validate()
        for field in self.reads.values():
            x, y, w, h = field.roi
            if (
                not 0 < field.threshold <= 1
                or not 0 < w < 720
                or not 0 < h <= (510 if field.axis == "vertical" and w <= 640 else 180)
                or abs(x) >= 1280
                or abs(y) >= 720
                or not field.pattern
            ):
                raise ValueError("Invalid field")
            if field.anchor:
                refs.add(field.anchor)
            field.parse("")
        for wait in self.waits.values():
            if not wait.targets or set(wait.targets) - self.scenes.keys():
                raise ValueError("Unknown wait destination")
        for cmd in self.commands.values():
            if cmd.offset is not None:
                dx, dy, dw, dh = cmd.offset
                if any((dx, dw, dh)) or not -60 <= dy <= -30:
                    raise ValueError("Unsafe relative button offset")
            if cmd.source not in self.scenes or not cmd.targets or set(cmd.targets) - self.scenes.keys():
                raise ValueError("Unknown screen")
            refs.add(cmd.control)
            if confirm := cmd.confirmation:
                if confirm.source not in self.scenes or confirm.source in cmd.targets or cmd.overlay:
                    raise ValueError("Invalid confirmation source")
                refs.update((confirm.input, confirm.control))
        if refs - nodes:
            raise ValueError("Invalid workflow references")


class Battle(Workflow, kw_only=True):
    centered_controls: dict[str, tuple[int, int, int, int]]
    targets: dict[str, Target]
    regions: dict[str, Region]
    max_scrolls: int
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

    def validate(self, nodes):
        super().validate(nodes)
        close = self.commands.get("close_result")
        if (
            not close
            or not close.confirmation
            or close.source != "result"
            or close.targets != ["idle"]
            or close.control != self.signals.get("Exit")
            or close.confirmation.source != "keep"
            or close.confirmation.control != self.signals.get("KeepYes")
            or self.signals.get("KeepNo") == close.confirmation.control
            or not {"KeepYes", "KeepNo", "Exit"} <= self.centered_controls.keys()
        ):
            raise ValueError("Unbound receipt controls")
        if self.guard not in nodes:
            raise ValueError("Missing observation guard")
        if not 2 <= self.max_scrolls <= 20 or self.ocr.keys() - nodes:
            raise ValueError("Invalid list plan")
        for region in self.regions.values():
            if region.header not in self.signals or {region.enter, region.switch} - self.commands.keys():
                raise ValueError("Invalid region")
        for target in self.targets.values():
            if target.observation_only:
                if not target.title or any(
                    (
                        target.region,
                        target.select,
                        target.fight,
                        target.level,
                        target.pattern,
                        target.row_read,
                    )
                ):
                    raise ValueError("Read-only target cannot have a battle route")
                continue
            if target.row_read:
                row = self.reads.get(target.row_read)
                command = self.commands.get(target.select)
                if not row or not command or row.anchor != command.control:
                    raise ValueError("Missing row evidence")
            if target.level:
                if (
                    not target.difficulty
                    or not target.successor
                    or target.successor == target.level
                    or not target.pattern
                    or target.fight not in self.commands
                    or re.fullmatch(target.pattern, "")
                ):
                    raise ValueError("Incomplete named level")
            if target.region not in self.regions or target.select not in self.commands or not target.title:
                raise ValueError("Invalid target")
        self.region_rules()
        if set(self.secondary) - self.scenes.keys():
            raise ValueError("Unbound secondary scene")
        for signal, (x, y, w, h) in self.centered_controls.items():
            if signal not in self.signals or not (
                -640 <= x < x + w <= 640 and 0 <= y < y + h <= 720 and w < 320 and h < 160
            ):
                raise ValueError("Invalid control bounds")


class Manifest(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    version: Literal[1]
    pages: dict[str, str]
    public_entries: dict[str, Entry]
    interference: dict[str, Interference]
    primary_inputs: dict[str, Literal["navigation", "startup", "task"]]
    mandatory_stops: list[str]
    center_bands: list[str]
    vertical_lists: list[str]
    battle: Battle
    activities: dict[str, Workflow] = msgspec.field(default_factory=dict)

    def workflows(self):
        return (self.battle, *self.activities.values())

    def bindings(self):
        for spec in self.workflows():
            for cmd in spec.commands.values():
                yield spec, cmd

    def guarded_inputs(self, links):
        for spec, cmd in self.bindings():
            yield links[cmd.entry][-1], cmd.control, spec.scenes[cmd.source], cmd.offset
            if tail := cmd.confirmation:
                yield tail.input, tail.control, spec.scenes[tail.source], None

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
        self.entry_for("observe")
        for spec in self.workflows():
            spec.validate(nodes)
        entries = [c.entry for _, c in self.bindings()]
        declared = {name for name, entry in self.public_entries.items() if entry.role == "task"}
        if set(entries) != declared or len(entries) != len(declared):
            raise ValueError("Ambiguous task bindings")
        waits = [w.entry for spec in self.workflows() for w in spec.waits.values()]
        passive = {n for n, e in self.public_entries.items() if e.role == "wait"}
        if set(waits) != passive or len(waits) != len(passive):
            raise ValueError("Ambiguous wait bindings")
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
        mandatory = set(self.mandatory_stops)
        if not mandatory or not mandatory <= stops or len(mandatory) != len(self.mandatory_stops):
            raise ValueError("Missing mandatory guard")
        for entry in self.public_entries:
            if links[entry][: len(self.mandatory_stops)] != self.mandatory_stops:
                raise ValueError("Entry bypasses mandatory guard")
        barriers = {group.barrier for group in self.interference.values()} | mandatory
        local = set(self.battle.local_stops)
        if not local or not local <= stops or local & barriers:
            raise ValueError("Missing task barriers")
        task_inputs = {}
        for spec, command in self.bindings():
            extra = set(spec.local_stops)
            if not extra <= stops:
                raise ValueError("Missing activity barriers")
            successors = links[command.entry]
            if not successors:
                raise ValueError("Empty task route")
            if command.overlay:
                group = self.interference.get(command.overlay)
                if (
                    not group
                    or spec.scenes[command.source] not in group.owned
                    or group.guard not in successors[:-1]
                ):
                    raise ValueError("Unowned popup")
            final = [spec.scenes[t] for t in command.targets]
            if confirm := command.confirmation:
                action = successors[-1]
                branches = links[action]
                if branches.count(confirm.input) != 1 or confirm.input in task_inputs:
                    raise ValueError("Unbound confirmation")
                split = branches.index(confirm.input)
                before, after = branches[:split], branches[split + 1 :]
                # Only an owned dialog may take priority over its own stop
                # signals. All generic popups must still stop before it.
                required = {n for g in self.interference.values() for n in (g.guard, g.barrier)}
                if (
                    not required <= set(before) <= stops
                    or confirm.input in self.public_entries
                    or confirm.input == action
                    or self.primary_inputs.get(confirm.input) != "task"
                    or links[confirm.input] != final
                    or not (mandatory | local | extra) <= set(after[: -len(final)]) <= stops
                    or after[-len(final) :] != final
                ):
                    raise ValueError("Unsafe confirmation route")
                task_inputs[confirm.input] = action
                final = branches
            if (
                not successors
                or not (barriers | local | extra) <= set(successors[:-1])
                or not set(successors[:-1]) <= stops
                or self.primary_inputs.get(successors[-1]) != "task"
                or links[successors[-1]] != final
                or successors[-1] in task_inputs
            ):
                raise ValueError("Invalid task action route")
            task_inputs[successors[-1]] = command.entry
        for spec in self.workflows():
            for w in spec.waits.values():
                targets = [spec.scenes[t] for t in w.targets]
                steps = links[w.entry]
                prefix = steps[: -len(targets)]
                if (
                    steps[-len(targets) :] != targets
                    or not set(prefix) <= stops
                    or not (barriers | local | set(spec.local_stops)) <= set(prefix)
                ):
                    raise ValueError("Unsafe passive wait")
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
            if entry.role not in {"observe", "position", "wait"}:
                continue
            seen = set()
            todo = [name]
            while todo:
                current = todo.pop()
                if current in seen:
                    continue
                seen.add(current)
                role = self.primary_inputs.get(current)
                if entry.role in {"observe", "wait"} and (role or current in actions):
                    raise ValueError(f"{name}: passive inspection reaches an input")
                if entry.role == "position" and role and role != "startup":
                    raise ValueError(f"{name}: positioning reaches an unrelated input")
                todo.extend(links[current])
            if entry.role == "position" and set(self.pages.values()) - seen:
                raise ValueError(f"{name}: missing page recognition")

    def validate_domains(self, domains, links, recognizers):
        """Inputs stay local. Only shared navigation may provide positive evidence across domains."""
        if domains.keys() != links.keys():
            raise ValueError("Ambiguous resource ownership")
        common = domains[self.entry_for("position")]
        public = {*self.pages.values(), *self.mandatory_stops}
        public.update(k for k, v in self.public_entries.items() if v.role not in ("task", "wait"))
        public.update(k for k, role in self.primary_inputs.items() if role != "task")
        for group in self.interference.values():
            public.update([group.guard, group.barrier, *group.actions])
        if not common or any(domains[k] != common for k in public):
            raise ValueError("Public domain mismatch")

        def references(key):
            node = recognizers[key]
            yield from node.get("all_of", ())
            yield from node.get("any_of", ())
            if color := node.get("color_filter"):
                yield color

        for key, owner in domains.items():
            if owner == common and any(domains.get(n) != common for n in (*links[key], *references(key))):
                raise ValueError("Foreign public dependency")
            if color := recognizers[key].get("color_filter"):
                if (
                    domains.get(color) not in (owner, common)
                    or not {"lower", "upper"} <= recognizers[color].keys()
                ):
                    raise ValueError("Unverified OCR color reference")
        assigned = {common}
        for workflow in self.workflows():
            entries = {c.entry for c in workflow.commands.values()}
            owner = domains[next(iter(entries))]
            local = entries | {links[k][-1] for k in entries} | set(workflow.local_stops)
            tails = [c.confirmation for c in workflow.commands.values() if c.confirmation]
            local.update(c.input for c in tails)
            local.update(w.entry for w in workflow.waits.values())
            if not owner or owner in assigned or any(domains[k] != owner for k in local):
                raise ValueError("Task domain mismatch")
            assigned.add(owner)
            # Safety labels may prove a scene, but can never supply an input box.
            # A composite control or a confirmation tail cannot bypass this distinction.
            protected = {workflow.signals[k] for k in workflow.read_only_signals}
            controls = {c.control for c in workflow.commands.values()}
            controls.update(c.control for c in tails)
            checked = set()
            while protected and controls:
                key = controls.pop()
                if key in protected:
                    raise ValueError("Read-only signal used as control")
                if key not in checked:
                    checked.add(key)
                    controls.update(references(key))
            # Local StopTask nodes may recognize a competing task to refuse an input.
            # They must never serve as a positive source, control, field or nested matcher.
            evidence = set(workflow.scenes.values())
            evidence.update(set(workflow.signals.values()) - set(workflow.local_stops))
            evidence.update(c.control for c in workflow.commands.values())
            evidence.update(c.control for c in tails)
            evidence.update(f.anchor for f in workflow.reads.values() if f.anchor)
            seen = set()
            while evidence:
                key = evidence.pop()
                if key in seen:
                    continue
                if domains[key] not in (owner, common) or key in local or key in self.public_entries:
                    raise ValueError("Foreign task evidence")
                seen.add(key)
                evidence.update(references(key))

    def overlay_rules(self, recognizers):
        """Exempt only the owned layer from its Or barrier. Keep the stacking guard and all peers."""
        rules = {}
        bound = set()
        for spec, cmd in self.bindings():
            if not cmd.overlay:
                continue
            group = self.interference[cmd.overlay]
            scene = spec.scenes[cmd.source]
            signal = group.owned[scene]
            positive = recognizers[scene].get("all_of", [])
            peers = recognizers[group.barrier].get("any_of", [])
            if len(set(peers)) < 2 or len(set(positive)) < 2 or signal not in recognizers:
                raise ValueError("Missing popup ownership evidence")
            if signal in peers:
                # A task explicitly working inside this popup must prove it owns the panel.
                evidence = recognizers[signal].get("any_of", [])
                if not set(positive).intersection(evidence):
                    raise ValueError("Missing popup ownership evidence")
                remaining = [item for item in peers if item != signal]
            else:
                # A shared visual detail may collide with one alternative of a peer.
                # Keep its siblings in the barrier, and keep the stacking guard intact.
                parents = [v for v in peers if signal in recognizers[v].get("any_of", [])]
                alternatives = [v for v in positive if signal in recognizers[v].get("any_of", [])]
                if len(parents) != 1 or len(alternatives) != 1 or len(set(positive)) < 3:
                    raise ValueError("Missing shared control evidence")
                siblings = [v for v in recognizers[parents[0]]["any_of"] if v != signal]
                if not siblings:
                    raise ValueError("Cannot suppress entire peer")
                remaining = [v for v in peers if v != parents[0]] + siblings
            bound.add((cmd.overlay, scene))
            rules[cmd.entry] = {group.barrier: {"any_of": remaining}}
        if {(k, s) for k, g in self.interference.items() for s in g.owned} != bound:
            raise ValueError("Unused popup ownership")
        return rules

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
