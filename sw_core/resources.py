"""One resource contract for native jobs, route planning and the offline verifier."""

import json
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


class Entry(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    role: Literal["position", "observe", "edge", "task"]
    source: str | None = None
    target: str | None = None


class Interference(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    guard: str
    barrier: str
    actions: dict[str, Literal["dismiss", "local_recovery"]]


class Manifest(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    version: Literal[1]
    pages: dict[str, str]
    public_entries: dict[str, Entry]
    interference: dict[str, Interference]
    primary_inputs: dict[str, Literal["navigation", "startup", "task"]]
    center_bands: list[str]

    @classmethod
    def load(cls, bundle: Path, nodes: set[str], inputs: set[str]):
        data = json.loads((bundle / "manifest.json").read_bytes(), object_pairs_hook=unique)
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
        if "" in refs or refs - nodes:
            raise ValueError(f"Unknown manifest nodes: {sorted(refs - nodes)}")

    def validate_flow(self, links: dict[str, list[str]], stops: set[str]):
        """Check the parsed native graph as well as source JSON before accepting input."""
        actions = {name: group.guard for group in self.interference.values() for name in group.actions}
        barriers = {group.barrier for group in self.interference.values()}
        if not barriers | set(actions.values()) <= stops:
            raise ValueError("Interference checks must stop unsafe transitions")
        for steps in links.values():
            prior = set()
            for target in steps:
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
