"""Visible clusters, independent deadlines, and rejection of unstable marker evidence."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import msgspec
import pytest
from msgspec.structs import replace

from sw_core.contracts import Evidence, LedgerError, Takeover, UnknownPage
from sw_core.foreground import Visit
from sw_core.harvest import Options, visit
from sw_core.resources import BUNDLE, Workflow
from sw_core.state import Ledger
from tests.memory import active_ticket

NOW = datetime(2026, 12, 15, 23, 58, tzinfo=UTC)
ALL = Options()


class Cluster:
    def __init__(self, width=1280):
        definition = {}
        for folder in ("", "zh_cn"):
            raw = json.loads((BUNDLE / "manifest" / folder / "harvest.json").read_bytes())
            definition.update(raw["activities"]["harvest"])
        self.spec = msgspec.convert(definition, type=Workflow)
        self.manifest = SimpleNamespace(activities={"harvest": self.spec})
        self.width, self.runtime = width, self
        self.x, self.y = width // 2 + 60, 338
        self.marks = {
            "temple": [(self.x - 37, self.y - 34, 74, 68)],
            "energy": [self.at(-89, -127)],
            "mana": [self.at(-41, 89), self.at(107, -98), self.at(199, 94)],
            "gem": [self.at(-67, 168), self.at(88, 111), self.at(227, 179)],
        }
        self.go, self.actions, self.waits = [], [], 0
        self.ground, self.info, self.page = True, {}, "island"
        self.before = self.after = lambda: None
        batch = active_ticket(NOW)
        self.record = Ledger(0, batch, None, 0)

    def at(self, x, y):
        return self.x + x - 5, self.y + y - 6, 11, 13

    def read(self):
        return self.record

    def save(self, value):
        assert self.record.revision == value.revision
        self.record = replace(value, revision=value.revision + 1)
        return self.record

    def start(self, now=NOW):
        ctx = Visit(self, "harvest", "IslandHarvest", self, None, now)
        ctx.panel.go = self.go.append
        return ctx

    def observation(self):
        return self

    def match(self, names):
        assert names == [self.spec.scenes[self.page]]
        return names[0], [50, 50, 60, 60]

    def boxes(self, name):
        signal = next(k for k, v in self.spec.signals.items() if v == name)
        return self.marks.get(signal, [])

    def covers(self, area):
        return self.ground

    def text(self, field, box):
        return field.parse(
            self.info[self.current].get(next(k for k, v in self.spec.reads.items() if v is field), "")
        )

    def checked(self, step, check, *, restrict):
        kind = next(k for k, cmd in self.spec.commands.items() if cmd == step)
        self.before()
        if not check(self):
            raise UnknownPage("Rejected")
        if kind in self.spec.catalog["groups"]:
            assert self.record.pending
            # A physical icon disappears together with both near-identical template hits.
            self.marks[kind] = [
                box
                for box in self.marks[kind]
                if abs(box[0] - restrict[0]) > 2 or abs(box[1] - restrict[1]) > 2
            ]
        else:
            assert not self.record.pending
            if kind in self.spec.catalog["bodies"]:
                assert any(
                    restrict[0] <= b[0]
                    and restrict[1] <= b[1]
                    and restrict[0] + restrict[2] >= b[0] + b[2]
                    and restrict[1] + restrict[3] >= b[1] + b[3]
                    for b in self.marks[kind]
                )
                self.current = kind
            if kind == "unselect":
                assert restrict == (self.width // 2 + 383, 483, 34, 34)
        self.actions.append((kind, restrict))
        self.page = step.targets[0]
        return Evidence(step.entry, (self.spec.scenes[self.page],), 2)

    def run(self, entry, expected):
        assert entry == self.spec.waits["settle"].entry
        self.waits += 1
        self.after()
        return Evidence(entry, tuple(expected), 1)


ENERGY = Options(True, False, False)
MANA = Options(False, True, False)
INFO = {
    "extractor": ("能量提取机", "+1个/12分", "60个 (剩余时间 11:59:10)"),
    "mine": ("魔力水晶矿", "+1个/10小时", "3个（剩余时间28:45:56)"),
    "fountain": ("魔力之泉", "+630个／1小时", "6000个(剩余时间09:31:12)"),
    "giant": ("水晶巨人", "+1个/8小时", "3个(剩余时间22:45:26)"),
    "dragon": ("水晶巨龙", "+1个/8小时", "4个（剩余时间29:10:31）"),
}


def buildings(d):
    for i, (name, values) in enumerate(INFO.items()):
        d.marks[name] = [d.at(i * 70 - 190, 20)]
        d.info[name] = dict(zip(("title", "rate", "timer"), values, strict=True))


@pytest.mark.parametrize("width", [1280, 1680])
def test_all_visible_even_without_identity_and_verified_fallback(width):
    d = Cluster(width)
    ctx = d.start()
    assert visit(ctx, ALL) == NOW + timedelta(hours=4)
    assert len(d.actions) == d.waits == 7
    assert len(ctx.ledger.receipts[ctx.task]) == 7
    assert all(r.status == "collected" for r in ctx.ledger.receipts[ctx.task].values())
    assert ctx.ledger.possible_credit and not ctx.ledger.pending


@pytest.mark.parametrize("width", [1280, 1680])
def test_info_cache_survives_reset_and_collect_refreshes_only_enabled_category(width):
    d = Cluster(width)
    buildings(d)
    for k in ("mana", "gem", "energy"):
        d.marks[k] = []
    ctx = d.start()
    due = NOW + timedelta(hours=9, minutes=29, seconds=12)
    assert visit(ctx, ALL) == due
    assert len(d.actions) == 4 * len(INFO)
    assert ctx.receipt("mine").values["full_at"] == int(NOW.timestamp()) + 28 * 3600 + 45 * 60 + 56
    assert ctx.receipt("extractor").values["interval"] == 720
    assert ctx.receipt("fountain").values["amount"] == 630
    assert ctx.receipt("giant").values["capacity"] == 3
    d.actions.clear()
    assert visit(d.start(NOW + timedelta(hours=1)), ALL) == due
    assert not d.actions
    d.marks["energy"] = [d.at(-89, -127)]
    d.marks["mana"] = [d.at(-40, 88)]
    d.info["extractor"]["timer"] = "60个(剩余时间00:30:20)"
    later = d.start(NOW + timedelta(hours=2))
    assert visit(later, ENERGY) == later.now + timedelta(minutes=28, seconds=20)
    assert [k for k, _ in d.actions] == ["energy", "extractor", "details", "accept", "unselect"]
    assert d.marks["mana"] and not later.ledger.pending
    assert later.receipt("fountain") == ctx.receipt("fountain")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("title", "水晶巨龙"),
        ("title", ""),
        ("rate", ""),
        ("rate", "+0个/12分"),
        ("timer", "60个(剩余时间72:20:00)"),
        ("timer", "60个(剩余时间11:61:00)"),
        ("timer", ""),
    ],
)
def test_bad_clock_closes_panel_without_losing_verified_collection(key, value):
    d = Cluster()
    buildings(d)
    d.info["extractor"][key] = value
    ctx = d.start()
    assert visit(ctx, ENERGY) == NOW + timedelta(hours=4)
    assert d.page == "island" and d.actions[-1][0] == "unselect"
    assert not ctx.ledger.pending and ctx.receipt("extractor").status == "collected"


def test_no_safe_ground_means_no_information_taps():
    d = Cluster()
    buildings(d)
    d.ground = False
    assert visit(d.start(), ENERGY) == NOW + timedelta(hours=4)
    assert d.actions == [("energy", d.at(-89, -127))]


def test_duplicated_detections_are_one_marker_and_other_switches_stay_off():
    d = Cluster()
    d.marks["mana"] = [d.at(-41, 89), d.at(-40, 89)]
    visit(d.start(), MANA)
    assert d.actions == [("mana", d.at(-41, 89))]
    assert d.marks["energy"] and d.marks["gem"]


def test_all_disabled_and_malformed():
    d = Cluster()
    ctx = d.start()
    assert visit(ctx, Options(False, False, False)) == ctx.midnight
    with pytest.raises(Takeover):
        visit(ctx, Options(1))
    assert not d.go and not d.actions and not d.record.receipts


@pytest.mark.parametrize("issue", ["missing", "two_temples", "too_many", "overlap", "late"])
def test_ambiguous_evidence(issue):
    d = Cluster()
    if issue == "missing":
        d.marks["temple"].clear()
    if issue == "two_temples":
        d.marks["temple"].append(d.at(50, -87))
    if issue == "too_many":
        d.marks["energy"].append(d.at(-70, 128))
    if issue == "overlap":
        d.marks["mana"] = [d.at(-89, -127)]
    if issue == "late":
        d.before = lambda: d.marks["gem"].append(d.at(-80, -125))
        with pytest.raises(Takeover):
            visit(d.start(), ENERGY)
        assert d.record.pending
    else:
        assert visit(d.start(), ENERGY) == NOW + timedelta(hours=4)
    assert not d.actions


@pytest.mark.parametrize("fault", ["changed", "animation", "anchor_lost"])
def test_no_replay_after_unsafe_action(fault):
    d = Cluster()
    if fault == "changed":
        d.before = lambda: d.marks["energy"].clear()
    if fault == "animation":
        d.after = lambda: d.marks["energy"].append(d.at(-90, -127))
    if fault == "anchor_lost":
        d.after = lambda: d.marks["temple"].clear()
    with pytest.raises(Takeover):
        visit(d.start(), ENERGY)
    assert d.record.pending and not d.record.receipts
    assert len(d.actions) == int(fault != "changed")
    with pytest.raises(LedgerError):
        d.start()


@pytest.mark.parametrize("width", [1280, 1680])
def test_native_building_menu_and_safe_deselect(width):
    """Use the public patches at their shifted input positions. No private frame is needed."""
    import cv2
    import numpy as np

    from sw_core.foreground import Panel
    from sw_core.harvest import _grass
    from tests.memory import device_for, scene

    def paste(frame, name, x, y, lang="common"):
        png = BUNDLE / "image" / lang / "harvest" / (name + ".png")
        part = cv2.imdecode(np.frombuffer(png.read_bytes(), np.uint8), 1)
        h, w = part.shape[:2]
        frame[y : y + h, x : x + w] = part
        return x + w // 2, y + h // 2

    shift = (width - 1280) // 2
    island = scene("Island", width=width)
    selected = scene(width=width)
    panel = scene(width=width)
    paste(island, "temple_zoom", shift + 609, 482)
    body = paste(island, "extractor", shift + 446, 157)
    info = paste(selected, "info", width - 230, 602)
    paste(selected, "edit", width - 97, 603)
    accept = paste(panel, "confirm", shift + 598, 550, "zh_cn")
    paste(panel, "charge", shift + 375, 440, "zh_cn")
    selected[483:517, shift + 1023 : shift + 1057] = (63, 172, 144)
    dev = device_for(island)
    after_click = iter((selected, panel, selected, island))

    def click(x, y):
        dev.driver.inputs.append((x, y))
        dev.driver.frames.clear()
        dev.driver.frames.append(next(after_click))
        return True

    dev.driver.click = click
    ui = Panel(dev, "harvest", lambda: None)
    view = ui.view("island")
    assert not _grass(view)
    assert ui.act("extractor", restrict=view.box("extractor")) == "selected"
    assert ui.act("details") == "info"
    assert ui.act("accept") == "selected"
    key, region = _grass(ui.view("selected"))
    assert ui.act("unselect", lambda fresh: fresh.covers(key), restrict=region) == "island"
    assert dev.driver.inputs == [body, info, accept, (shift + 1040, 500)]


def test_shared_marker_does_not_borrow_another_mana_buildings_timer():
    d = Cluster()
    buildings(d)
    d.marks["mana"] = [d.at(90, 153)]
    ctx = d.start()
    assert visit(ctx, MANA) == NOW + timedelta(hours=4)
    assert ctx.receipt("fountain").values["remaining"] == 34272
    assert ctx.receipt("mana_1").status == "collected"


@pytest.mark.parametrize(("remaining", "expected"), [(900, 900), (82800, 14400)])
def test_expired_hidden_building_rechecks_without_delaying_earlier_timers(remaining, expected):
    d = Cluster()
    d.marks["energy"] = d.marks["gem"] = []
    before = d.start()
    before.note("extractor", "tracked", NOW + timedelta(minutes=1))
    now = NOW + timedelta(minutes=2)
    before.note("dragon", "tracked", now + timedelta(seconds=remaining))
    assert visit(d.start(now), Options(True, False, True)) == now + timedelta(seconds=expected)
    assert not d.actions


@pytest.mark.parametrize("width", [1280, 1680])
def test_unique_body_and_collected_marker_share_clock_without_unknown_sibling_retry(width):
    d = Cluster(width)
    buildings(d)
    d.marks["fountain"] = [d.at(70, 24)]
    marker = d.at(132, -56)
    d.marks["mana"] = [marker]
    ctx = d.start()
    assert visit(ctx, MANA) == NOW + timedelta(hours=9, minutes=29, seconds=12)
    assert d.actions[0] == ("mana", marker)
    assert ctx.receipt("fountain").status == "tracked"
    assert not ctx.receipt("mana_1")


def test_animated_building_jitter_still_inspects_and_transient_miss_falls_back():
    d = Cluster()
    buildings(d)
    for k in ("energy", "mana", "gem"):
        d.marks[k] = []
    orig = d.marks["giant"][0]
    shifted = False

    def before():
        nonlocal shifted
        if not shifted and d.marks["giant"] == [orig]:
            d.marks["giant"] = [(orig[0], orig[1] + 3, orig[2], orig[3])]
            shifted = True

    d.before = before
    ctx = d.start()
    due = visit(ctx, Options(False, False, True))
    assert ctx.receipt("giant").status == "tracked"
    assert ctx.receipt("giant").values["capacity"] == 3
    assert due == NOW + timedelta(hours=22, minutes=43, seconds=26)

    # A flying building that temporarily stops matching mid-click must fall back to retry, not crash.
    d2 = Cluster()
    buildings(d2)
    for k in ("energy", "mana", "gem"):
        d2.marks[k] = []
    d2.before = lambda: (
        d2.marks["dragon"].clear()
        if d2.actions and d2.actions[-1][0] == "unselect" and getattr(d2, "current", None) == "giant"
        else None
    )
    ctx2 = d2.start()
    assert visit(ctx2, Options(False, False, True)) == NOW + timedelta(hours=4)
    assert ctx2.receipt("giant").status == "tracked" and ctx2.receipt("dragon") is None
