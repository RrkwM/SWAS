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
ALL = Options(1, 2, 2, 2, 3, 3, 3)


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
        assert names == [self.spec.scenes["island"]]
        return names[0], [50, 50, 60, 60]

    def boxes(self, name):
        signal = next(k for k, v in self.spec.signals.items() if v == name)
        return self.marks[signal]

    def checked(self, step, check, *, restrict):
        assert self.record.pending
        self.before()
        if not check(self):
            raise UnknownPage("Rejected")
        kind = next(k for k, cmd in self.spec.commands.items() if cmd == step)
        self.marks[kind].remove(restrict)
        self.actions.append((kind, restrict))
        return Evidence(step.entry, (self.spec.scenes["island"],), 2)

    def run(self, entry, expected):
        assert entry == self.spec.waits["settle"].entry
        self.waits += 1
        self.after()
        return Evidence(entry, tuple(expected), 1)


@pytest.mark.parametrize("width", [1280, 1680])
def test_cluster_independent_clocks_and_cross_reset(width):
    device = Cluster(width)
    before = device.record.batch
    ctx = device.start()
    assert visit(ctx, ALL) == NOW + timedelta(hours=1)
    assert len(device.actions) == device.waits == 7
    assert ("mana", device.at(107, -98)) in device.actions
    assert all(not device.marks[k] for k in ("energy", "mana", "gem"))
    assert len(ctx.ledger.receipts["IslandHarvest"]) == 7
    assert all(r.status == "collected" for r in ctx.ledger.receipts["IslandHarvest"].values())
    assert ctx.receipt("gem_2").due == int((NOW + timedelta(hours=3)).timestamp())
    assert ctx.ledger.batch == before
    assert visit(device.start(NOW + timedelta(minutes=5)), ALL) == NOW + timedelta(hours=1)
    assert device.go == ["home"]
    device.marks["mana"] = [device.at(107, -98)]
    device.marks["energy"] = [device.at(-89, -127)]
    assert visit(device.start(NOW + timedelta(hours=1)), ALL) == NOW + timedelta(hours=2)
    assert device.actions[-1][0] == "energy" and device.marks["mana"]
    later = device.start(NOW + timedelta(hours=2))
    assert visit(later, ALL) == NOW + timedelta(hours=3)
    assert later.receipt("mana_2").status == "collected"
    assert later.receipt("mana_1").status == later.receipt("mana_3").status == "unseen"
    assert later.receipt("gem_2") == ctx.receipt("gem_2")


def test_disabled_unbound_or_missing():
    d = Cluster()
    ctx = d.start()
    assert visit(ctx, Options()) == ctx.midnight
    assert not d.go and not d.actions and not ctx.ledger.receipts
    visit(ctx, Options(giant_hours=1))
    assert ctx.receipt("giant").status == "unbound" and not d.go
    d.marks["temple"] = []
    visit(ctx, ALL)
    assert ctx.receipt("extractor").status == "no_anchor"
    assert not d.actions


def test_explicit_identity_and_invisible_same_kind():
    d = Cluster()
    ctx = d.start()
    d.marks["gem"] = [d.at(-67, 168), d.at(88, 111), d.at(325, -96)]
    visit(ctx, Options(mine_hours=2, giant_hours=4, mine_offset="88,111", giant_offset="227,179"))
    assert d.actions == [("gem", d.at(88, 111))]
    assert ctx.receipt("mine").status == "collected"
    assert ctx.receipt("giant").status == "unseen" and not ctx.receipt("dragon")
    assert ctx.receipt("giant").due - ctx.receipt("mine").due == 7200


@pytest.mark.parametrize("ambiguous", ["two_temples", "too_many", "two_close", "outside"])
def test_ambiguous_evidence(ambiguous):
    d = Cluster()
    if ambiguous == "two_temples":
        d.marks["temple"].append(d.at(50, -87))
    if ambiguous == "too_many":
        d.marks["energy"].append(d.at(-70, 128))
    if ambiguous == "two_close":
        d.marks["energy"].append(d.at(-84, -126))
    if ambiguous == "outside":
        d.marks["energy"] = [d.at(321, 0)]
    visit(d.start(), Options(extractor_hours=3))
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
        visit(d.start(), Options(extractor_hours=2))
    assert d.record.pending and not d.record.receipts
    assert len(d.actions) == int(fault != "changed")
    with pytest.raises(LedgerError):
        d.start()


@pytest.mark.parametrize(
    "options",
    [
        Options(extractor_hours=True),
        Options(mine_hours=-1),
        Options(dragon_hours=25),
        Options(fountain_hours=1, fountain_offset="2"),
        Options(forest_hours=2, forest_offset="0,222"),
    ],
)
def test_reject_bad_authorization_before_navigation(options):
    d = Cluster()
    with pytest.raises(Takeover):
        visit(d.start(), options)
    assert not d.go and not d.actions


@pytest.mark.parametrize("issue", ["overlap", "disabled", "changed", "other_changed"])
def test_shared_marker_or_late_neighbour_never_clicked(issue):
    d = Cluster()
    ctx = d.start()
    choice = Options(extractor_hours=2)
    if issue == "disabled":
        choice = Options(mine_hours=2, mine_offset="88,111", giant_offset="90,112")
        visit(ctx, choice)
    elif issue == "overlap":
        d.marks["mana"] = [d.at(-89, -127)]
        visit(ctx, choice)
    else:
        channel = "energy" if issue == "changed" else "gem"
        d.before = lambda: d.marks[channel].append(d.at(-80, -125))
        with pytest.raises(Takeover):
            visit(ctx, choice)
        assert d.record.pending
    assert not d.actions
