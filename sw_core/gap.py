"""One map battle for a remainder smaller than the client's minimum repeat count."""

import re

from sw_core.contracts import Screen, Takeover
from sw_core.foreground import Panel


def _one(items):
    if len(items) != 1:
        raise Takeover("AmbiguousDailyTarget")
    return items[0]


def _inset(box, x=10, y=6):
    left, top, w, h = box
    return left - x, top - y, w + 2 * x, h + 2 * y


def _center_y(box):
    return box[1] + box[3] // 2


def same_quote(before, after):
    # A constrained OCR pass can trim a few edge pixels. The entire button
    # must still occupy the same location and show the same verified price.
    a, price = before
    b, live_price = after
    return price == live_price and all(abs(x - y) <= 4 for x, y in zip(a, b, strict=True))


def chapter_quote(reader, target, control):
    """The player-selected named stage, difficulty, price and battle button must share a row."""
    difficulty = reader.match("story_difficulty")
    if not difficulty or difficulty[1] != target.difficulty:
        raise Takeover("WrongDifficulty")
    label = _one(
        [
            b
            for text, b in reader.frame.items(reader.spec.reads["story_label"], None)
            if text[1] == target.level
        ]
    )
    low, high = reader.spec.catalog["story_band"]
    button = _one(
        [
            tuple(b)
            for b in reader.frame.boxes(control)
            if b[0] > label[0] + label[2] and low <= _center_y(b) - _center_y(label) <= high
        ]
    )
    price = reader.match("story_cost", button)
    if not price:
        raise Takeover("MissingStoryPrice")
    # The chapter list displays no clear stamp. The following stage must
    # be unlocked on the very same difficulty, with a separate live quote.
    next_label = reader.match("story_successor", label)
    low, high = reader.spec.catalog["story_step"]
    following = [
        b
        for b in reader.frame.boxes(reader.spec.signals["NextEpisode"])
        if abs(b[0] - button[0]) <= 16 and low <= _center_y(b) - _center_y(button) <= high
    ]
    if (
        not next_label
        or next_label[1] != target.successor
        or len(following) != 1
        or not reader.match("story_cost", following[0])
    ):
        raise Takeover("UnverifiedChapterProgress")
    return _inset(button, 16, 10), int(price[0])


def _scrollable(boxes):
    candidates = [b for b in boxes if _center_y(b) > 410]
    if not candidates:
        raise Takeover("NoScrollAnchor")
    return max(candidates, key=_center_y)


class SingleRun:
    """Use the ordinary world map. Never start repeat combat to solve a partial gap."""

    def __init__(self, owner):
        self.owner = owner
        self.panel = Panel(owner.device, "gap", self._check)
        self.ready = None
        self.result = None

    def _check(self):
        if self.owner.runtime.bridge.input_failed:
            raise Takeover("InputUnconfirmed")

    def _area(self, wanted):
        p = self.panel
        previous = None
        for _ in range(p.catalog["scrolls"]):
            view = p.view("dungeons")
            rows = view.items("dungeons")
            identity = tuple(sorted((text[1], box[1]) for text, box in rows))
            matches = [b for text, b in rows if text[1] == wanted.title]
            if matches:
                tile = _one(matches)
                p.act(
                    "target",
                    lambda v: [b for t, b in v.items("dungeons") if t[1] == wanted.title] == [tile],
                    restrict=_inset(tile),
                )
                return
            if not identity or identity == previous:
                break
            previous = identity
            anchor = _scrollable([b for _, b in rows])
            p.act("more", lambda v: any(b == anchor for _, b in v.items("dungeons")), restrict=_inset(anchor))
        raise Takeover("NoDailyStage")

    def _floors(self, view):
        name = view.match("chapter")
        if not name or name[0] != self.target.title:
            raise Takeover("WrongDailyStage")
        lines = sorted([(b[1], t[0], b) for t, b in view.items("floors")])
        if not lines or len(set(t for _, t, _ in lines)) != len(lines):
            raise Takeover("AmbiguousFloor")
        return lines

    def _bottom(self):
        p = self.panel
        prior = self._floors(p.view("tower"))
        stable = 0
        for _ in range(p.catalog["scrolls"]):
            anchor = _scrollable([b for _, _, b in prior])
            p.act("bottom", lambda v: self._floors(v) == prior, restrict=_inset(anchor))
            lines = self._floors(p.view("tower"))
            stable = stable + 1 if lines == prior else 0
            if stable >= 2:
                return lines[-1][1]
            prior = lines
        raise Takeover("NoStableFloor")

    def _quote(self, view):
        if self.target.level:
            area = view.match("chapter")
            level = view.match("difficulty")
            if not area or area[0] != self.target.title or not level or level[1] != self.target.difficulty:
                raise Takeover("WrongDifficulty")
            label = _one([b for t, b in view.items("level") if t[1] == self.target.level])
        else:
            _, floor, label = self._floors(view)[-1]
            if floor != self.floor:
                raise Takeover("UnstableFloor")
        button = _one(
            [
                b
                for b in view.boxes("fight")
                if b[0] > label[0] + label[2] and abs(_center_y(b) - _center_y(label)) < 64
            ]
        )
        _one(
            [
                b
                for b in view.boxes("complete")
                if b[0] < button[0] and abs(_center_y(b) - _center_y(button)) < 39
            ]
        )
        cost = _one([t for t, _ in view.items("price", button)])
        return button, int(cost[1])

    def _repeat_screen(self, v):
        scenes = self.owner.spec.scenes
        return bool(v.frame.match([scenes[k] for k in ("ready", "running", "result")])[0])

    def _ready(self, v):
        if self._repeat_screen(v):
            return False
        title = v.match("title")
        if not title:
            return False
        if self.target.level:
            if not re.fullmatch(self.target.pattern, title[0]):
                return False
        elif title[0] != self.target.title + self.floor:
            return False
        bolt = _one(v.boxes("energy"))
        start = _one(v.boxes("start"))
        if abs(start[0] - bolt[0]) > 112 or not 8 < _center_y(start) - _center_y(bolt) < 92:
            return False
        fee = _one([m for m, _ in v.items("amount", bolt)])
        return int(fee[1]) == self.price

    def prepare(self, source, key):
        target = self.owner.spec.targets[key]
        self.target = target
        if source.kind != "panel" or target.loot not in ("essence", "story"):
            raise Takeover("MissingIdleProof")
        region = self.owner.spec.regions[target.region]
        if source.fields.get("pool") != target.pool:
            source = self.owner._step(region.switch, source)
        source.require(pool="normal")
        if self.owner._step("leave_panel", source).kind != "idle":
            raise Takeover("PanelNotClosed")
        p = self.panel
        p.go("map")
        if target.level:
            p.act(p.catalog["room"], lambda v: len(v.boxes("chapter")) == 1)
            self.floor = target.level
            scene, action = "chapter", "episode"
        else:
            p.act(p.catalog["main"], lambda v: len(v.boxes("area")) == 1)
            self._area(target)
            self.floor = self._bottom()
            scene, action = "tower", "floor"
        quote = self._quote(p.view(scene))
        button, self.price = quote
        p.act(action, lambda v: same_quote(quote, self._quote(v)), restrict=_inset(button))
        if not self._ready(p.view("ready")):
            raise Takeover("SingleQuoteMismatch")
        self.ready = Screen(
            "ready",
            source.fields
            | dict(
                target=key,
                loot=target.loot,
                floor=self.floor,
                highest=True,
                cleared=True,
                price=self.price,
                size=1,
            ),
        )
        return self.ready

    def _won(self, v):
        if self._repeat_screen(v):
            return False
        signs = {self.target.title + self.floor}
        if self.target.level:
            signs = {
                self.floor + self.target.difficulty,
                self.target.title + self.floor + self.target.difficulty,
            }
        return not v.has("loss") and len([m for m, _ in v.items("victory") if m[0] in signs]) == 1

    def act(self, command, source, *, admit=None):
        p = self.panel
        if source != self.ready and source != self.result:
            raise Takeover("UnownedSingle")
        if command == "leave_single" and self.ready:
            dest = p.act("leave", self._ready)
            for _ in range(2):
                if dest == "world":
                    break
                dest = p.act("exit_" + dest)
        elif command == "start_single" and self.ready and admit:
            self.ready = None
            dest = p.act("fight", lambda view: self._ready(view) and admit())
            if dest == "manual":
                dest = p.act("auto", lambda v: v.has("manual") and not v.has("automatic"))
            if dest == "auto":
                dest = p.wait("outcome")
            if dest != "win" or not self._won(p.view("win")):
                raise Takeover("UnverifiedDailyWin")
            self.result = Screen("single_result", source.fields | dict(done=1, won=True))
            return self.result
        elif command == "close_single" and self.result:
            self.result = None
            if p.act("advance", self._won) == "receipt":
                p.act("keep")
            p.act("world", lambda v: len(v.boxes("world")) == 1)
        else:
            raise Takeover("ExpiredSingle")
        p.clean()
        return Screen("idle", {})
