"""Shortest verified transitions. Each edge owns its source check and destination proof."""

from collections import deque

from sw_core.contracts import Pipeline, UnknownPage


class NavService:
    def __init__(self, device: Pipeline):
        self.device = device
        self.spec = device.manifest
        self.pages = {terminal: key for key, terminal in self.spec.pages.items()}
        self.edges = {key: {} for key in self.spec.pages}
        for name, entry in self.spec.public_entries.items():
            if entry.role == "edge":
                self.edges[entry.source][entry.target] = name

    def path(self, start: str, target: str):
        queue = deque([(start, ())])
        seen = {start}
        while queue:
            current, steps = queue.popleft()
            if current == target:
                return steps
            for dest, entry in self.edges[current].items():
                if dest not in seen:
                    seen.add(dest)
                    queue.append((dest, (*steps, (entry, dest))))
        raise UnknownPage("Unreachable")

    def go(self, target: str) -> str:
        if target not in self.spec.pages:
            raise UnknownPage("UnknownTarget")
        proof = self.device.run(self.spec.entry_for("position"), set(self.pages))
        page = self.pages[proof.terminal]
        for entry, dest in self.path(page, target):
            proof = self.device.run(entry, {self.spec.pages[dest]})
            page = self.pages[proof.terminal]
        return page
