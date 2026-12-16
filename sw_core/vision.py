"""Read one frame via native Maa algorithms. No controller inputs in this layer."""

from sw_core.contracts import Screen, Takeover
from sw_core.resources import Battle


def verify_shared_cross(cross, shared, reason):
    # Wide screens may recognize a panel's own X as a notice control too.
    # A second position belongs to a distinct layer.
    x, y, w, h = cross
    if len(shared) > 1 or any(
        not (x <= u + a // 2 < x + w and y <= v + b // 2 < y + h) for u, v, a, b in shared
    ):
        raise Takeover(reason)


class Reader:
    def __init__(self, spec: Battle, frame):
        self.spec = spec
        self.frame = frame
        self.matches = {}

    def locate(self, name):
        if name not in self.matches:
            self.matches[name] = self.frame.match([name])[1]
        return self.matches[name]

    def has(self, signal):
        return bool(self.locate(self.spec.signals[signal]))

    def centered_control(self, signal):
        """The entire confirmation key must belong to the current dialog."""
        boxes = self.frame.boxes(self.spec.signals[signal])
        if len(boxes) != 1:
            raise Takeover("AmbiguousButton")
        left, top, width, height = self.spec.centered_controls[signal]
        left += self.frame.width // 2
        x, y, w, h = boxes[0]
        if not (left <= x < x + w <= left + width and top <= y < y + h <= top + height):
            raise Takeover("MisplacedButton")
        return tuple(boxes[0])

    def verify_retention(self):
        self.centered_control("Exit")
        questions = self.frame.boxes(self.spec.signals["Drop"])
        yes = self.centered_control("KeepYes")
        no = self.centered_control("KeepNo")
        if len(questions) != 1 or self.has("Team"):
            return False
        left, top, width, height = questions[0]
        return left < yes[0] + yes[2] // 2 < self.frame.width // 2 < no[0] + no[
            2
        ] // 2 < left + width and top + height < min(yes[1], no[1])

    def match(self, key, box=None):
        rule = self.spec.reads[key]
        if box is None and rule.anchor:
            box = self.locate(rule.anchor)
            if not box:
                return None
        return self.frame.text(rule, box)

    def meters(self):
        out = {}
        ordinary = self.has("Normal")
        if ordinary != self.has("Dimension"):
            out["pool"] = "normal" if ordinary else "dimension"
            if pair := self.match("water" if ordinary else "dimension_water"):
                out.update(energy=int(pair[1]), capacity=int(pair[2]))
        if ordinary and self.has("Luck"):
            number = self.match("luck")
            if number and int(number[0]) > 0:
                out["luck"] = int(number[0])
            elif self.match("zero_wide") and self.match("zero_focus"):
                out["luck"] = 0
        return out

    def offers(self, *, locations=False):
        """Only match a product, amount and price belonging to one currency icon."""
        items = {}
        for box in self.frame.boxes(self.spec.signals["Crystal"]):
            name = self.match("product", box)
            if not name:
                continue
            amount = self.match("gain", box)
            price = self.match("cost", box)
            tier = name[1]
            if not amount or not price or tier in items:
                raise Takeover("AmbiguousOffer")
            item = dict(cost=int(price[0]), gain=int(amount[1]))
            if self.spec.catalog["Crystal"].get(tier) != item:
                raise Takeover("PriceChanged")
            items[tier] = dict(product="energy", currency="Crystal", tier=tier, **item)
            if locations:
                items[tier]["rect"] = tuple(box)
        return items

    def selectable(self, target):
        """Prove that the matched control and its full row identify the same target."""
        if target.observation_only:
            return False
        if not target.row_read:
            return True
        boxes = self.frame.boxes(self.spec.reads[target.row_read].anchor)
        if len(boxes) != 1:
            return False
        left, top, width, height = self.spec.reads["stage_rows"].roi
        x, y, w, h = boxes[0]
        left += self.frame.width // 2
        if not (left <= x + w // 2 < left + width and top <= y < y + h <= top + height):
            return False
        title = self.match(target.row_read, boxes[0])
        return bool(title and title[0] == target.title)

    def stage(self, key):
        if key in self.spec.catalog["titles"]:
            full = self.match(self.spec.catalog["titles"][key])
            if full:
                import re

                for code, t in self.spec.targets.items():
                    if t.pattern and (match := re.fullmatch(t.pattern, full[0])):
                        if t.loot == "awakening" and not self.match("awakening_required"):
                            return {}
                        return dict(target=code, floor=match.groupdict().get("floor", t.level))
                    if t.loot == "essence" and full[0].startswith(t.title):
                        floor = full[0][len(t.title) :]
                        if floor:
                            return dict(target=code, floor=floor)
        text = self.match(key)
        if text:
            for code, t in self.spec.targets.items():
                if (
                    not t.pattern
                    and not t.observation_only
                    and t.loot != "essence"
                    and text[0].startswith(t.title)
                ):
                    floor = text[0][len(t.title) :]
                    if floor:
                        return dict(target=code, floor=floor)
        return {}

    def kind(self):
        scenes = self.spec.scenes
        name, _ = self.frame.match([v for k, v in scenes.items() if k not in self.spec.secondary])
        return next((k for k, v in scenes.items() if v == name), "unknown")

    def read(self):
        kind = self.kind()
        out = {}
        if kind in {"panel", "running", "result"}:
            out = self.meters()
        if kind in {"running", "result"}:
            out.update(self.stage("stage"))
            if progress := self.match("progress"):
                out.update(progress=int(progress[1]), size=int(progress[2]))
                if kind == "running":
                    out["done"] = out["progress"]
                    out["sold"] = self.has("Stamp")
                    if self.match("round_victory"):
                        out["transition"] = True
                    if self.has("Moon"):
                        out["moon"] = True
            if kind == "result":
                counts = self.match("summary")
                if (
                    (not counts or int(counts[1]) > int(counts[2]))
                    and out.get("target")
                    and self.spec.targets[out["target"]].level
                ):
                    counts = self.match("story_summary")
                if counts and int(counts[1]) <= int(counts[2]):
                    if "size" in out and int(counts[2]) != out["size"]:
                        raise Takeover("BatchDenominatorChanged")
                    out.update(done=int(counts[1]), failed=int(counts[3] or 0))
                if self.has("FullEnd"):
                    out["reason"] = "full"
                elif out.get("failed") and self.match("defeat"):
                    out["reason"] = "defeat"
                out["sold"] = self.has("Stamp")
        elif kind == "floors":
            regions = [name for name, region in self.spec.regions.items() if self.has(region.header)]
            if len(regions) == 1:
                out["region"] = regions[0]
            candidates = {k: t for k, t in self.spec.targets.items() if t.region == out.get("region")}
            prefix = "dimension_" if any(t.pool == "dimension" for t in candidates.values()) else ""
            title = self.match(prefix + "selected_stage")
            floor = self.match(prefix + "floor")
            cost = self.match("unit")
            if title and floor and cost:
                ids = [code for code, t in candidates.items() if t.title == title[0]]
                if len(ids) == 1:
                    level = floor.groupdict().get("floor", floor[0])
                    rows = self.match(prefix + "list_rows")
                    if rows and rows.groupdict().get("floor", level) != level:
                        raise Takeover("InconsistentFloor")
                    if rows and "number" in floor.groupdict():
                        # The localized list grammar pairs each level with its clear stamp.
                        rule = self.spec.reads[prefix + "floor"]
                        labels = [rule.parse(part) for part in rows[0].split("|")[::2]]
                        if not all(labels) or len(labels) < 2:
                            raise Takeover("InconsistentFloor")
                        numbers = [int(label["number"]) for label in labels]
                        if any(b != a + 1 for a, b in zip(numbers, numbers[1:])):
                            raise Takeover("InconsistentFloor")
                    out.update(
                        target=ids[0],
                        floor=level,
                        cleared=self.has("Cleared"),
                        fight=self.has("Fight"),
                        rows=rows[0] if rows else "",
                        price=int(cost[0]),
                    )
        elif kind == "chapter":
            title = self.match("selected_stage")
            if title:
                for code, t in self.spec.targets.items():
                    if t.level and self.has(self.spec.regions[t.region].header):
                        out["region"] = t.region
                        if title[0] == t.title:
                            out["target"] = code
        elif kind == "ready":
            out.update(self.stage("prepared"))
            checked = self.has("Checked")
            if checked != self.has("Unchecked"):
                out["checked"] = checked
            if quote := self.match("quote"):
                out.update(price=int(quote[1]), size=int(quote[2]))
            target = self.spec.targets.get(out.get("target"))
            if (
                target
                and target.loot == "awakening"
                and self.spec.reads["awakening"].calibrated
                and (percent := self.match("awakening"))
            ):
                out["awakening"] = int(percent[1])
        elif kind == "full":
            out["inventory"] = "rune"
        elif kind == "bag":
            if pair := self.match("inventory"):
                out.update(count=int(pair[1]), display_total=int(pair[2]))
        elif kind == "bag_menu":
            if number := self.match("badge"):
                out["count"] = int(number[0])
        elif kind == "selection":
            out.update(scope="result", preset=True, sold=self.has("Stamp"))
            if self.has("Mark"):
                out["selected"] = True
        elif kind in {"result_quote", "bag_quote"}:
            out["scope"] = "bag" if kind == "bag_quote" else "result"
            if cost := self.match("mana"):
                out["mana"] = int(cost[1])
            if kind == "bag_quote" and (count := self.match("counter")):
                out["count"] = int(count[1])
        if kind in {"selection", "result_quote", "quality"} and self.has("Header"):
            out.update(self.stage("stage"))
            if progress := self.match("progress"):
                out.update(progress=int(progress[1]), size=int(progress[2]))
            if self.has("Stamp"):
                out["sold"] = True
        return Screen(kind, out)
