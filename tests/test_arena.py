"""In-memory receipts and click-frame checks with the actual localized field parsers."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from types import SimpleNamespace

import msgspec
import pytest

from sw_core import arena
from sw_core.contracts import LedgerError, Policy, Takeover
from sw_core.foreground import View, Visit
from sw_core.resources import BUNDLE, Workflow, read_manifest
from sw_core.state import Ledger
from tests.memory import active_ticket

NOW = datetime(2026, 12, 16, 9, 30, tzinfo=timezone(timedelta(hours=8)))


@lru_cache(maxsize=1)
def definitions():
    return read_manifest(BUNDLE)["activities"]


def workflow(name):
    return msgspec.convert(definitions()[name], type=Workflow)


class Frame:
    """Synthetic recognition results. Coordinates move with either the modal or the right rail."""

    def __init__(self, spec, kind, width=1280):
        self.spec, self.kind, self.width = spec, kind, width
        self.rects, self.fields, self.tokens = {}, {}, {}

    def set(self, signal, *rects):
        self.rects[signal] = list(rects)
        return self

    def box(self, x, y, w=56, h=30):
        return x + (self.width - 1280) // 2, y, w, h

    def match(self, names):
        for name in names:
            if name == self.spec.scenes[self.kind]:
                return name, [1, 1, 1, 1]
            if matches := self.boxes(name):
                return name, matches[0]
        return None, None

    def boxes(self, name):
        return next(
            (
                self.rects[key]
                for key, value in self.spec.signals.items()
                if value == name and key in self.rects
            ),
            [],
        )

    def _field(self, field):
        return next(k for k, v in self.spec.reads.items() if v == field)

    def text(self, field, box):
        return field.parse(self.fields.get(self._field(field), ""))

    def items(self, field, box):
        return [
            (m, rect) for text, rect in self.tokens.get(self._field(field), []) if (m := field.parse(text))
        ]

    def view(self):
        return View(self.spec, self, self.kind)


class Simulation:
    """Keep the real Visit lock, transition spec, Scene dispatch and input verifier."""

    def __init__(self, domain, task, frames, *, batch=None, reserve=0):
        self.spec = workflow(domain)
        self.manifest = SimpleNamespace(activities={domain: self.spec})
        self.runtime = self
        self.frames = frames
        self.calls, self.restricted, self.before = [], {}, {}
        self.state = Ledger(0, batch, None, 0, foreground={"WorldBoss": reserve})
        self.domain, self.task = domain, task
        self.ctx = self.resume()

    def resume(self):
        policy = Policy(20, False, False, 0, False, False, False)
        ctx = Visit(self, self.domain, self.task, self, policy, NOW)
        ctx.panel.go = lambda page: self.calls.append(page)
        return ctx

    def read(self):
        return self.state

    def save(self, updated):
        assert updated.revision == self.state.revision
        self.state = msgspec.structs.replace(updated, revision=updated.revision + 1)
        return self.state

    def observation(self):
        return self.frames[0]

    def checked(self, step, verify, *, restrict=None):
        key = next(k for k, v in self.spec.commands.items() if v == step)
        frame = self.frames[0]
        assert frame.kind == step.source, (key, frame.kind, step.source)
        if key in self.before:
            self.before[key](frame)
        if not verify(frame):
            raise Takeover("ChangedFrame")
        if restrict:
            self.restricted[key] = restrict
        self.calls.append(key)
        self.frames.pop(0)
        target = self.frames[0].kind
        assert target in step.targets
        return SimpleNamespace(terminal=self.spec.scenes[target])

    def run(self, entry, targets):
        assert any(w.entry == entry for w in self.spec.waits.values())
        self.frames.pop(0)
        terminal = self.spec.scenes[self.frames[0].kind]
        assert terminal in targets
        self.calls.append("wait")
        return SimpleNamespace(terminal=terminal)


def screen(kind, width=1280):
    f = Frame(workflow("arena"), kind, width)
    b = f.box
    if kind == "gate":
        f.tokens["destinations"] = [("竞技场", (width - 490, 256, 93, 32))]
        f.tokens["move"] = [("移动", (width - 153, 254, 54, 32))]
    if kind == "landing":
        f.set("challenge", b(1020, 426))
    if kind in {"first", "again"}:
        f.set("close", b(1100 if kind == "first" else 1016, 84))
        f.fields[kind + "_wings"] = "14/10" if kind == "first" else "13/10"
        f.fields["crystals"] = "+2"
        if kind == "first":
            f.set("active", b(168, 223, 93, 51)).set("wing", b(997, 156), b(997, 259)).set(
                "prize", b(852, 280, 32, 35)
            )
            f.tokens["first_lines"] = [
                ("阿米尔", b(445, 190)),
                ("战斗", b(990, 184)),
                ("+8", b(884, 177)),
                ("格利迪", b(443, 294)),
                ("战斗", b(991, 288)),
                ("+10", b(787, 279)),
                ("+2", b(848, 276, 68, 34)),
                ("拉扎克", b(444, 394)),
                ("正在准备", b(981, 387, 103)),
            ]
            f.tokens["clock"] = [("8", b(566, 384)), ("01:22:33", b(584, 383, 142))]
        else:
            f.tokens["again_lines"] = [
                ("格利迪", b(370, 396)),
                ("14:59:43", b(487, 377, 146)),
                ("正在准备", b(906, 384, 103)),
            ]
    if kind == "ready":
        f.tokens["opponent"] = [("格利迪", b(801, 125, 88, 32))]
        f.set("team", *(b(90 + i * 91, 147) for i in range(4))).set("fee", b(1065, 453)).set(
            "start", b(1080, 509)
        )
    if kind == "won":
        f.fields["payout"] = "2"
    if kind == "choice":
        f.set("continue", b(354, 352)).set("halt", b(844, 352))
    if kind == "manual":
        f.set("manual", b(177, 620))
    return f


def run_frames(width=1280):
    frames = [
        screen(k, width)
        for k in (
            "gate",
            "landing",
            "first",
            "ready",
            "manual",
            "automatic",
            "won",
            "choice",
            "again",
            "choice",
            "landing",
            "island",
        )
    ]
    return Simulation("arena", "ArenaNPC", frames, batch=active_ticket(NOW, "running"))


@pytest.mark.parametrize("width", [1280, 1680])
def test_rival_win_uses_cooldowns_and_exact_row(width):
    sim = run_frames(width)
    due = arena.visit(sim.ctx, arena.Options("N1 > n2"))
    assert due == NOW + timedelta(hours=1, minutes=22, seconds=33)
    assert sim.ctx.receipt("n1").due == int((NOW + timedelta(hours=14, minutes=59, seconds=43)).timestamp())
    assert sim.ctx.receipt("n1").values == dict(before=14, wings=13, capacity=10, cost=1, crystals=2)
    assert sim.restricted["firstPick"] == (984 + (width - 1280) // 2, 282, 70, 42)
    assert sim.restricted["enter"][0] == width - 160
    assert sim.calls == [
        "routes",
        "enter",
        "open",
        "firstPick",
        "launch",
        "enable",
        "wait",
        "award",
        "review",
        "againClose",
        "stop",
        "leave",
    ]
    assert sim.state.pending is None and sim.state.batch.ticket == "running"


@pytest.mark.parametrize("bad", ["n0", "n10", "n3,n3", "rival", "n1,", "阿米尔", "跨服战"])
def test_reject_unlimited_or_foreign_target(bad):
    sim = run_frames()
    with pytest.raises(Takeover):
        arena.visit(sim.ctx, arena.Options(bad))
    assert not sim.calls


@pytest.mark.parametrize("key", [f"n{i}" for i in range(1, 10)])
def test_every_limited_rival_has_an_independent_receipt(key):
    sim = run_frames()
    names = {v: k for k, v in sim.spec.catalog["rivals"].items()}
    other = "n1" if key != "n1" else "n2"
    for page, field, index, npc in [
        (2, "first_lines", 3, key),
        (2, "first_lines", 7, other),
        (3, "opponent", 0, key),
        (8, "again_lines", 0, key),
    ]:
        row = sim.frames[page].tokens[field]
        row[index] = names[npc], row[index][1]
    due = arena.visit(sim.ctx, arena.Options(key))
    assert due == NOW + timedelta(hours=14, minutes=59, seconds=43)
    assert sim.ctx.receipt(key).status == "won" and sim.ctx.receipt(key).due == int(due.timestamp())
    assert sim.ctx.receipt(other) is None


@pytest.mark.parametrize(
    "case", ["blocked", "disabled", "wrong_row", "price", "reward", "changed", "two", "capacity"]
)
def test_no_unverified_rival_input(case):
    sim = run_frames()
    first = sim.frames[2]
    if case == "blocked":
        first.set("blocked", first.box(458, 76))
    if case == "disabled":
        first.set("active")
    if case == "wrong_row":
        first.set("prize", first.box(852, 384, 32, 35))
    if case == "price":
        first.set("wing", first.box(997, 156))
    if case == "reward":
        first.tokens["first_lines"][6] = ("+8", first.box(848, 276, 68, 34))
    if case == "changed":
        sim.before["firstPick"] = lambda f: f.fields.update(first_wings="11/10")
    if case == "two":
        first.tokens["first_lines"].append(("战斗", first.box(994, 289)))
    if case == "capacity":
        first.fields["first_wings"] = "14/0"
    with pytest.raises(Takeover):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert "firstPick" not in sim.calls


@pytest.mark.parametrize("cause", ["other", "wings", "still_ready", "defeat", "unknown_team"])
def test_unconfirmed_fight_never_replayed(cause):
    sim = run_frames()
    row = sim.frames[8]
    if cause == "wings":
        row.fields["again_wings"] = "14/10"
    if cause == "other":
        row.tokens["again_lines"] = []
    if cause == "still_ready":
        row.tokens["again_lines"][1] = ("00:00:00", row.box(487, 377, 146))
    if cause == "defeat":
        sim.frames[6] = screen("lost")
    if cause == "unknown_team":
        sim.frames[3].set("team")
    with pytest.raises(Takeover):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert sim.state.pending and sim.ctx.receipt("n1") is None
    with pytest.raises(LedgerError):
        sim.resume()


@pytest.mark.parametrize(
    "before,review,after,valid",
    [
        (7, 7, 7, True),
        (7, 6, 7, True),
        (9, None, 9, True),
        (10, 9, 9, True),
        (7, 6, 5, False),
        (7, 7, 6, False),
        (7, 7, 8, False),
        (10, 10, 10, False),
        (10, None, 10, False),
        (14, 13, 14, False),
        (7, 5, 6, False),
    ],
)
def test_one_wing_tick_for_receipt_and_review(before, review, after, valid):
    sim = run_frames()
    sim.frames[2].fields["first_wings"] = f"{before}/10"
    if review is not None:
        sim.frames[7].fields["again_wings"] = f"{review}/10"
    sim.frames[8].fields["again_wings"] = f"{after}/10"
    if valid:
        arena.visit(sim.ctx, arena.Options("n1"))
        assert not sim.state.pending and sim.ctx.receipt("n1").values["wings"] == after
    else:
        with pytest.raises(Takeover):
            arena.visit(sim.ctx, arena.Options("n1"))
        assert sim.state.pending and sim.ctx.receipt("n1") is None


@pytest.mark.parametrize(
    "start,reuse,after,good", [(8, 9, 8, True), (8, 9, 9, False), (8, 9, 7, False), (10, 11, 10, False)]
)
def test_reuse_is_before_payment_and_consumes_the_same_tick(start, reuse, after, good):
    row = screen("again")
    row.tokens["again_lines"] = [
        ("格利迪", row.box(370, 396)),
        ("战斗", row.box(918, 393)),
        ("+10+2", row.box(711, 378, 140, 43)),
    ]
    row.set("prize", row.box(779, 384, 32, 35)).set("wing", row.box(924, 362, 56, 34))
    row.fields["again_wings"] = f"{start}/10"
    prompt = screen("reuse")
    prompt.fields["again_wings"] = f"{reuse}/10"
    prompt.set("yes", prompt.box(451, 442))
    result = screen("again")
    result.fields["again_wings"] = f"{after}/10"
    sim = Simulation(
        "arena", "ArenaNPC", [row, prompt, screen("automatic"), screen("won"), screen("choice"), result]
    )
    if good:
        assert arena._fight(sim.ctx, "again", "n1", 0)
        assert sim.ctx.receipt("n1").values["wings"] == after and not sim.state.pending
    else:
        with pytest.raises(Takeover):
            arena._fight(sim.ctx, "again", "n1", 0)
        assert sim.state.pending and sim.ctx.receipt("n1") is None


def test_merged_crystal_requires_anchored_recheck():
    f = screen("again")
    f.tokens["again_lines"] = [
        ("拉扎克", f.box(370, 396)),
        ("战斗", f.box(918, 393)),
        ("+10+2", f.box(711, 378, 140, 43)),
    ]
    f.set("prize", f.box(779, 384, 32, 35)).set("wing", f.box(924, 362, 56, 34))
    assert arena._rivals(f.view(), f.spec.catalog)["n2"].prize == 2
    f.fields["crystals"] = "+3"
    with pytest.raises(Takeover):
        arena._rivals(f.view(), f.spec.catalog)


def test_reserve_and_default_off():
    sim = run_frames()
    assert arena.visit(sim.ctx, arena.Options()) == sim.ctx.midnight
    assert sim.calls == []
    sim.frames[3:] = [screen("landing"), screen("island")]
    assert arena.visit(sim.ctx, arena.Options("n1", wing_reserve=14)) == NOW + timedelta(minutes=30)
    assert "firstPick" not in sim.calls and sim.calls[-1] == "leave"


def roster(width, *, fights=9, wings=14):
    """Scroll all nine rows, then challenge in reverse order from the last page."""
    names = {value: name for name, value in workflow("arena").catalog["rivals"].items()}
    frames = [screen("gate", width), screen("landing", width)]
    for start in range(1, 8, 2):
        page = screen("first", width)
        b = page.box
        page.fields["first_wings"] = f"{wings}/10"
        lines = page.tokens["first_lines"] = []
        page.set("wing", *(b(997, y) for y in (159, 259, 359)))
        page.set("prize", *(b(852, y, 32, 35) for y in (180, 280, 380)))
        for index in range(3):
            y = index * 100
            lines.extend(
                [
                    (names[f"n{start + index}"], b(443, 194 + y)),
                    ("战斗", b(991, 188 + y)),
                    ("+10", b(787, 179 + y)),
                    ("+2", b(848, 176 + y, 68, 34)),
                ]
            )
        frames.append(page)
    ready = screen("ready", width)
    ready.tokens["opponent"] = [(names["n9"], ready.box(801, 125, 88, 32))]
    frames.append(ready)
    for i in range(9, 9 - fights, -1):
        frames.extend([screen("won", width), screen("choice", width)])
        wings -= 1
        page = screen("again", width)
        b = page.box
        page.fields["again_wings"] = f"{wings}/10"
        page.tokens["again_lines"][0] = (names[f"n{i}"], b(370, 396))
        page.tokens["again_lines"][1] = (f"{i + 1:02}:07:08", b(487, 377, 146))
        if i > 1:
            page.tokens["again_lines"].extend(
                [
                    (names[f"n{i - 1}"], b(370, 296)),
                    ("战斗", b(918, 293)),
                    ("+10+2", b(711, 278, 140, 43)),
                ]
            )
            page.set("prize", b(779, 284, 32, 35)).set("wing", b(924, 262, 56, 34))
        frames.append(page)
        if i > 10 - fights:
            prompt = screen("reuse", width)
            prompt.fields["again_wings"] = f"{wings}/10"
            frames.append(prompt.set("yes", b(451, 442)))
    frames.extend(screen(k, width) for k in ("choice", "landing", "island"))
    return Simulation("arena", "ArenaNPC", frames)


ORDER = tuple(f"n{i}" for i in range(9, 0, -1))


@pytest.mark.parametrize("width", [1280, 1680])
def test_zero_limit_clears_nine_in_order_and_uses_earliest_new_cooldown(width):
    sim = roster(width)
    options = arena.Options(" > ".join(ORDER))
    assert options.max_fights == 0
    assert arena.visit(sim.ctx, options) == NOW + timedelta(hours=2, minutes=7, seconds=8)
    assert sim.calls.count("firstNext") == 3 and sim.calls.count("againPick") == 8
    assert sim.calls.count("award") == 9 and sim.calls.count("reuse") == 8
    assert tuple(sim.state.receipts["ArenaNPC"]) == ORDER
    assert all(sim.ctx.receipt(key).status == "won" for key in ORDER)
    assert sim.ctx.receipt("n1").values["wings"] == 5
    assert sim.calls[-1] == "leave" and not sim.state.pending


@pytest.mark.parametrize(
    "limit,wings,reserve,fights,minutes",
    [(1, 14, 0, 1, 1), (3, 14, 0, 3, 1), (0, 3, 1, 2, 30), (2, 3, 1, 2, 30)],
)
def test_round_limit_and_wing_reserve_stop_only_when_binding(limit, wings, reserve, fights, minutes):
    sim = roster(1280, fights=fights, wings=wings)
    due = arena.visit(sim.ctx, arena.Options(",".join(ORDER), reserve, limit))
    assert due == NOW + timedelta(minutes=minutes)
    assert tuple(sim.state.receipts["ArenaNPC"]) == ORDER[:fights]
    assert sim.calls.count("award") == fights and not sim.state.pending


@pytest.mark.parametrize(
    "targets,wings,reserve,delay",
    [
        ("n1,n2", 0, 3, timedelta(hours=2)),
        ("n1,n2", 2, 3, timedelta(hours=1)),
        ("n2", 2, 3, timedelta(hours=1, minutes=22, seconds=33)),
        ("n2", 0, 3, timedelta(hours=2)),
    ],
)
def test_next_run_needs_both_a_ready_rival_and_enough_wings(targets, wings, reserve, delay):
    sim = run_frames()
    sim.frames[2].fields["first_wings"] = f"{wings}/10"
    sim.frames[3:] = [screen("landing"), screen("island")]
    assert arena.visit(sim.ctx, arena.Options(targets, reserve)) == NOW + delay
    assert "firstPick" not in sim.calls and sim.calls[-1] == "leave"
    assert sim.ctx.receipt("n2").status == "cooling" and not sim.ctx.receipt("n1")


def test_unknown_rival_does_not_block_other_ready_rows_or_grant_a_fight():
    sim = run_frames()
    sim.frames[2:2] = [screen("first"), screen("first")]
    assert arena.visit(sim.ctx, arena.Options("n3,n1")) == NOW + timedelta(minutes=15)
    assert sim.calls.count("firstPick") == 1 and sim.ctx.receipt("n1").status == "won"
    assert sim.ctx.receipt("n3") is None and not sim.state.pending


@pytest.mark.parametrize("limit", [-1, 10, False, 0.5])
def test_invalid_fight_limit_cannot_open_arena(limit):
    sim = run_frames()
    with pytest.raises(Takeover, match="InvalidArenaLimits"):
        arena.visit(sim.ctx, arena.Options("n1", max_fights=limit))
    assert not sim.calls


@pytest.mark.parametrize("rival", ["阿米尔", "泰依翰"])
@pytest.mark.parametrize("at_click", [True, False])
def test_duplicate_identity_on_priced_row_blocks_selection(rival, at_click):
    sim = run_frames()

    def overlap(frame):
        frame.tokens["first_lines"][0] = (rival, frame.box(570, 294))

    if at_click:
        sim.before["firstPick"] = overlap
    else:
        overlap(sim.frames[2])
    with pytest.raises(Takeover, match="AmbiguousRival"):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert "firstPick" not in sim.calls and "launch" not in sim.calls


@pytest.mark.parametrize(
    "names",
    [
        (),
        ("阿米尔",),
        ("泰依翰",),
        ("格利迪", "拉扎克"),
        ("普通玩家",),
        ("格利迪", "普通玩家"),
        ("格利迪", "Unknown"),
    ],
)
def test_mismatched_or_missing_ready_identity_never_launches(names):
    sim = run_frames()
    frame = sim.frames[3]
    frame.tokens["opponent"] = [(n, frame.box(801, 125, 88, 32)) for n in names]
    with pytest.raises(Takeover):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert "launch" not in sim.calls and sim.state.pending


@pytest.mark.parametrize("extra", ["普通玩家", "PlayerX", "02:33:55"])
def test_rival_row_rejects_unknown_name_and_conflicting_countdown(extra):
    sim = run_frames()
    frame = sim.frames[2]
    frame.tokens["first_lines"].append((extra, frame.box(571, 281, 141, 31)))
    with pytest.raises(Takeover, match="AmbiguousRival"):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert "firstPick" not in sim.calls and not sim.state.pending


@pytest.mark.parametrize("extra", ["PlayerX", "陌生姓名"])
def test_ambiguous_rival_on_cooldown_cannot_credit_a_victory(extra):
    sim = run_frames()
    frame = sim.frames[8]
    frame.tokens["again_lines"].append((extra, frame.box(455, 396, 62, 30)))
    with pytest.raises(Takeover, match="AmbiguousRival"):
        arena.visit(sim.ctx, arena.Options("n1"))
    assert "launch" in sim.calls and sim.state.pending and not sim.ctx.receipt("n1")


def test_clock_artifact_requires_a_separate_anchored_read():
    frame = screen("first")
    frame.tokens["first_lines"].append(("三01:22:33", frame.box(560, 377, 172, 45)))
    # Only the separate clock region supplies the value. The extra character
    # from the icon cannot be silently interpreted as an additional digit.
    frame.tokens["clock"] = [("02:03:04", frame.box(584, 383, 142))]
    assert arena._rivals(frame.view(), frame.spec.catalog)["n2"].seconds == 7384
    frame.tokens["clock"] = []
    assert "n2" not in arena._rivals(frame.view(), frame.spec.catalog)


@pytest.mark.parametrize(
    "mutation",
    [
        {"task": ""},
        {"floor": ""},
        {"target": " "},
        {"loot": ""},
        {"size": 0},
        {"pre_energy": None},
        {"pre_capacity": 0},
        {"cost": 0},
        {"progress": 11},
        {"max_wins": 1},
        {"status": "starting"},
        {"minimized": False},
        {"mode": "single"},
        {"sale_done": True},
        {"due": 0},
        {"observed_at": int(NOW.timestamp()) + 1},
        {"mission_row": "story"},
        {"ticket": "settled"},
    ],
)
def test_front_visit_rejects_incomplete_or_closed_online_evidence(mutation):
    sim = run_frames()
    batch = msgspec.structs.replace(sim.state.batch, **mutation)
    sim.state = msgspec.structs.replace(sim.state, batch=batch, last_ticket="settled")
    with pytest.raises(Takeover, match="BusyLane"):
        sim.resume()
    assert not sim.calls and not sim.state.pending
