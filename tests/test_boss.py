"""An enabled boss holds ordinary energy even before the first visit."""

import json
import re
from datetime import timedelta

import pytest
from msgspec.structs import replace

from sw_core import boss
from sw_core.contracts import LedgerError, Takeover
from sw_core.resources import BUNDLE
from sw_core.state import Receipt, StateStore
from tests.memory import active_ticket
from tests.test_arena import NOW, Frame, Simulation, workflow

TASK = "WorldBoss"


def fight_frames(*, count=1, left=3, energy=160, width=1280, fill=False):
    spec = workflow("boss")

    def screen(kind, *signals, **fields):
        frame = Frame(spec, kind, width)
        for signal in signals:
            frame.set(signal, frame.box(400, 200))
        frame.fields.update(fields)
        return frame

    mode = "single" if count == 1 else "triple"

    def detail(remaining):
        return screen(
            "detail",
            mode,
            "fight",
            attempts=f"剩余次数 {remaining}/3",
            energy=f"{energy - (left - remaining) * 10}/120",
        )

    def ready(i, members=20):
        if count == 1:
            return screen("ready", "once", "start_one", "auto", members=f"{members}/20")
        return screen(
            "ready",
            "multiple",
            "start_three",
            "auto",
            "team1",
            "team2",
            "team3",
            f"slot{i}",
            members=f"{members}/20",
            **{f"card{j}": f"{members}/20" for j in range(1, 4)},
        )

    def score():
        if count == 1:
            return screen("score", "bottom", damage="12345")
        return screen("score", "top", **{f"column{i}": str(12340 + i) for i in range(1, 4)})

    frames = [screen("world", "enter"), detail(left)]
    if fill:
        frames.append(ready(1, 0))
    frames.extend(ready(i) for i in range(1, count + 1))
    frames.extend([screen("movie"), score()])
    frames.append(
        screen("one", "confirm")
        if count == 1
        else screen("three", "last", "reward_x", **{f"row{i}": f"伤害 {12340 + i}" for i in range(1, 4)})
    )
    frames.extend([score(), detail(max(left - count, 0)), screen("world")])
    return frames


def service(**kw):
    return Simulation("boss", TASK, fight_frames(**kw), reserve=30)


@pytest.mark.parametrize("left", [3, 2, 1])
@pytest.mark.parametrize("width", [1280, 1680])
def test_single_ticket_releases_only_one_slice(left, width):
    sim = service(left=left, width=width)
    due = boss.visit(sim.ctx, boss.Options())
    assert due == (NOW + timedelta(seconds=35) if left > 1 else sim.ctx.midnight)
    assert sim.state.foreground.get(TASK, 0) == 10 * (left - 1)
    assert sim.ctx.receipt("attempts").values == dict(left=left - 1, previous=160, energy=150, cost=10)
    assert not sim.state.pending and sim.calls.count("start_one") == 1


@pytest.mark.parametrize("left", [1, 2])
@pytest.mark.parametrize("changed", ["valid", "wrong", "counter", "disabled"])
@pytest.mark.parametrize("width", [1280, 1680])
def test_retained_triple_selection_with_disabled_fight_can_change_to_single(left, changed, width):
    sim = service(left=left, width=width)
    retained = fight_frames(count=3, left=left, width=width)[1]
    retained.rects.pop("fight")
    selected = sim.frames[1]
    sim.frames[1:1] = [retained, Frame(sim.spec, "choice", width)]
    if changed == "wrong":
        selected.rects["triple"] = selected.rects.pop("single")
    elif changed == "counter":
        selected.fields["attempts"] = "剩余次数 0/3"
    elif changed == "disabled":
        selected.rects.pop("fight")
        sim.frames[4:] = sim.frames[-1:]
    if changed in ("wrong", "counter"):
        with pytest.raises(Takeover, match="UnverifiedModeChange"):
            boss.visit(sim.ctx, boss.Options())
        assert "prepare" not in sim.calls
    else:
        boss.visit(sim.ctx, boss.Options())
        assert ("start_one" in sim.calls) == (changed == "valid")
    assert sim.calls[2:4] == ["open_three", "choose_one"]
    assert "start_three" not in sim.calls and not sim.state.pending


def test_over_cap_energy_reads_the_whole_counter_even_if_detection_drops_the_thousands_digit():
    energy = workflow("boss").reads["energy"]
    assert energy.only_rec
    for counter, expected in [
        ("3,780/500", ("3780", "500")),
        ("3，771/500", ("3771", "500")),
        ("7/500", ("7", "500")),
        ("12,345/120", ("12345", "120")),
    ]:
        assert energy.parse(counter).groups() == expected
    for invalid in ("3,78/500", "3 780/500", "3,7801500", "3,780/500 3", "3,780/0"):
        assert not energy.parse(invalid)


@pytest.mark.parametrize("width", [1280, 1680])
def test_attempts_cover_centered_panel_and_edge_anchored_variant(width):
    field = workflow("boss").reads["attempts"]
    assert field.origin == "center"
    x, y, w, h = field.roi
    x += width // 2
    assert x + w <= width and y <= 521 < 550 <= y + h
    for shift in ((width - 1280) // 2, width - 1280):
        assert x <= 922 + shift and 1049 + shift <= x + w


def test_whole_score_rejects_appended_or_malformed_digits():
    score = workflow("boss").reads["damage"]
    assert score.only_rec and score.origin == "center"
    for text in ("1,947,496", "1，947，496", "1.947.496", "1,947.496", "1947496"):
        assert score.parse(text).groups() == ("1947496",)
    for text in ("1.947.49", "9 1947496", "0,001", "1947-496", "1947.496", "1947.4965", "1,947,496-"):
        assert not score.parse(text)


def test_native_tab_anchors_cover_the_entire_formation_range():
    spec = workflow("boss")
    labels = json.loads((BUNDLE / "pipeline/boss/zh_cn/ocr.json").read_bytes())
    for index in range(1, spec.catalog["attempts"] + 1):
        symbol = spec.signals[f"team{index}"]
        if index > 1:
            assert spec.commands[("second", "third")[index - 2]].control == symbol
        expressions = labels[symbol]["expected"]
        for count in range(spec.catalog["team"] + 2):
            allowed = spec.catalog["min_team"] <= count <= spec.catalog["team"]
            for counter in (f"{count}/20", f"{count} / 20"):
                assert any(re.fullmatch(e, counter) for e in expressions) == allowed
        for invalid in ("10/19", "0/20", "110/20", "1 0/20"):
            assert not any(re.search(e, invalid) for e in expressions)


def test_triple_all_tabs_and_repeated_damage_order():
    sim = service(count=3, fill=True)
    assert boss.visit(sim.ctx, boss.Options("triple", True)) == sim.ctx.midnight
    assert sim.calls[3:7] == ["fill", "second", "third", "start_three"]
    assert not sim.state.pending and TASK not in sim.state.foreground
    sim.calls.clear()
    assert boss.visit(sim.resume(), boss.Options()) == sim.ctx.midnight
    assert not sim.calls


@pytest.mark.parametrize("wrong", ["energy", "reserve", "triple_short", "no_ticket", "no_fight"])
def test_no_downgrade_and_protected_pool(wrong):
    left = {"no_ticket": 0, "triple_short": 2}.get(wrong, 3)
    sim = service(count=3, left=left, energy=29 if wrong == "energy" else 30)
    if wrong == "reserve":
        sim.ctx.ledger = sim.state = replace(sim.state, foreground={TASK: 30, "Other": 1})
    if wrong == "no_fight":
        sim.frames[1].rects.pop("fight")
    sim.frames[2:] = [sim.frames[-1]]
    due = boss.visit(sim.ctx, boss.Options("triple"))
    assert due == (sim.ctx.midnight if left < 3 else NOW + timedelta(minutes=15))
    assert sim.calls == ["map", "enter", "close"] and sim.state.foreground.get(TASK, 0) == left * 10
    assert not sim.state.pending


@pytest.mark.parametrize(
    "pool,energy,can_pay", [("normal", 99, False), ("normal", 100, True), ("dimension", 10, True)]
)
def test_other_lane_remaining_price_is_protected(pool, energy, can_pay):
    batch = active_ticket(NOW, "id", pool=pool, cost=10)
    frames = fight_frames(energy=energy)
    if not can_pay:
        frames[2:] = frames[-1:]
    sim = Simulation("boss", TASK, frames, batch=batch, reserve=30)
    boss.visit(sim.ctx, boss.Options())
    assert ("start_one" in sim.calls) == can_pay
    assert sim.state.batch == batch


@pytest.mark.parametrize(
    "issue", ["mixed", "empty", "missing", "duplicate", "partial", "wrong_fee", "stale", "wrong_team"]
)
def test_formation_must_match_prior_to_payment(issue):
    sim = service(count=3, fill=issue == "empty")
    frame = sim.frames[2]
    if issue == "mixed":
        sim.frames[1].set("single", frame.box(400, 200))
    if issue == "missing":
        frame.rects.pop("slot1")
    if issue == "duplicate":
        frame.set("slot2", frame.box(40, 210))
    if issue == "partial":
        frame.fields["members"] = "19/20"
    if issue == "wrong_fee":
        frame.set("once", frame.box(400, 200))
    if issue == "stale":
        sim.before["start_three"] = lambda v: v.fields.update(card2="19/20")
    if issue == "wrong_team":
        sim.frames[3] = frame
    with pytest.raises(Takeover):
        boss.visit(sim.ctx, boss.Options("triple"))
    assert "start_three" not in sim.calls
    assert sim.state.foreground[TASK] == 30


@pytest.mark.parametrize("issue", ["wrong_after", "wrong_damage", "incomplete", "duplicate", "order"])
def test_incomplete_receipt_locks_reentry(issue):
    sim = service(count=3)
    loot = sim.frames[-4]
    if issue == "wrong_after":
        sim.frames[-2].fields["attempts"] = "剩余次数 1/3"
    if issue == "wrong_damage":
        sim.frames[-3].fields["column1"] = "54321"
    if issue == "incomplete":
        loot.rects.pop("last")
    if issue == "duplicate":
        loot.rects["reward_x"] *= 2
    if issue == "order":
        loot.fields["row1"], loot.fields["row3"] = loot.fields["row3"], loot.fields["row1"]
    with pytest.raises(Takeover):
        boss.visit(sim.ctx, boss.Options("triple"))
    assert sim.state.pending and sim.state.foreground[TASK] == 30
    with pytest.raises(LedgerError):
        sim.resume()


def test_reservation_follows_day_player_and_existing_receipts(tmp_path):
    store = StateStore(tmp_path, "account")
    catalog = workflow("boss").catalog
    day = NOW.date().isoformat()
    for left in range(3, -1, -1):
        row = Receipt(day, int(NOW.timestamp()), "deferred", values=dict(left=left))
        store.save(replace(store.read(), receipts={TASK: {"attempts": row}}, foreground={"Other": 7}))
        state = boss.reserve(store, TASK, True, NOW, catalog)
        assert state.foreground.get(TASK, 0) == left * 10 and state.foreground["Other"] == 7
        assert boss.reserve(store, TASK, True, NOW, catalog) == state
    assert boss.reserve(store, TASK, True, NOW + timedelta(days=1), catalog).foreground[TASK] == 30
    assert boss.reserve(store, TASK, False, NOW + timedelta(days=1), catalog).foreground == {"Other": 7}
    with pytest.raises(Takeover):
        boss.reserve(store, TASK, True, NOW - timedelta(seconds=1), catalog)


@pytest.mark.parametrize("wrong", ["149/120", "1/120", "150/110", "", "1 50/120"])
def test_actual_debit_must_match_quote_before_releasing_reserved_energy(wrong):
    sim = service()
    sim.frames[-2].fields.update(energy=wrong)
    with pytest.raises(Takeover):
        boss.visit(sim.ctx, boss.Options())
    assert sim.state.pending and sim.state.foreground[TASK] == 30
    assert sim.ctx.receipt("attempts").status == "observed"


@pytest.mark.parametrize("signal", ["once", "start_one", "fight", "energy"])
def test_ambiguous_price_or_balance_never_enters_battle(signal):
    sim = service()
    if signal == "energy":
        sim.frames[1].fields[signal] = "1 6/120"
    else:
        sim.frames[1 if signal == "fight" else 2].rects[signal] *= 2
    with pytest.raises(Takeover):
        boss.visit(sim.ctx, boss.Options())
    assert "start_one" not in sim.calls


@pytest.mark.parametrize("balance", [151, 160, 172])
def test_chest_credit_preserves_attempt_receipt_and_releases_reservation(balance):
    sim = service()
    sim.frames[-2].fields["energy"] = f"{balance}/120"
    boss.visit(sim.ctx, boss.Options())
    assert sim.state.pending is None and sim.state.foreground[TASK] == 20
    assert sim.ctx.receipt("attempts").values == dict(left=2, previous=160, energy=balance, cost=10)


@pytest.mark.parametrize("pool,after,floor", [("normal", 172, 9), ("normal", 145, 10), ("dimension", 172, 0)])
def test_parallel_chest_counts_only_proven_repeat_charges(pool, after, floor):
    batch = active_ticket(NOW, "parallel", pool=pool, progress=9)
    sim = Simulation("boss", TASK, fight_frames(), batch=batch, reserve=30)
    sim.frames[-2].fields["energy"] = f"{after}/120"
    boss.visit(sim.ctx, boss.Options())
    assert sim.state.pending is None and sim.state.batch == batch
    assert sim.state.paid_floor == floor
    assert sim.state.possible_credit == (pool == "normal")
    assert sim.state.front_spent == (10 if pool == "normal" else 0)


@pytest.mark.parametrize("pool,after", [("normal", 141), ("dimension", 149)])
def test_unpaid_repeat_limit_rejects_even_one_extra_debit(pool, after):
    batch = active_ticket(NOW, "parallel", pool=pool, progress=9)
    sim = Simulation("boss", TASK, fight_frames(), batch=batch, reserve=30)
    sim.frames[-2].fields["energy"] = f"{after}/120"
    with pytest.raises(Takeover, match="UnverifiedEnergy"):
        boss.visit(sim.ctx, boss.Options())
    assert sim.state.pending and sim.state.front_spent == sim.state.paid_floor == 0


@pytest.mark.parametrize("members", [0, 1, 9, 10, 12, 19, 20, 21])
def test_single_team_range(members):
    sim = service()
    sim.frames[2].fields["members"] = f"{members}/20"
    if 10 <= members <= 20:
        boss.visit(sim.ctx, boss.Options())
        assert "start_one" in sim.calls and not sim.state.pending
    else:
        with pytest.raises(Takeover):
            boss.visit(sim.ctx, boss.Options())
        assert "start_one" not in sim.calls and not sim.state.pending


@pytest.mark.parametrize("sizes", [(10, 19, 20), (17, 10, 14), (20, 20, 9), (10, 0, 12), (21, 11, 12)])
def test_triple_independent_team_counts(sizes):
    sim = service(count=3)
    for selected, frame in enumerate(sim.frames[2:5]):
        frame.fields.update({f"card{i}": f"{n}/20" for i, n in enumerate(sizes, 1)})
        frame.fields["members"] = f"{sizes[selected]}/20"
    if all(10 <= n <= 20 for n in sizes):
        boss.visit(sim.ctx, boss.Options("triple"))
        assert "start_three" in sim.calls and not sim.state.pending
    else:
        with pytest.raises(Takeover):
            boss.visit(sim.ctx, boss.Options("triple"))
        assert "start_three" not in sim.calls and not sim.state.pending


def test_single_charge_with_natural_tick_below_capacity():
    sim = service(energy=110)
    sim.frames[-2].fields["energy"] = "101/120"
    boss.visit(sim.ctx, boss.Options())
    assert sim.ctx.receipt("attempts").values["energy"] == 101


@pytest.mark.parametrize("key", ["members", "card1", "card2", "card3", "energy"])
def test_extra_digit_in_counter_does_not_authorize_fill_or_credit(key):
    triple = key.startswith("card")
    sim = service(count=3 if triple else 1, fill=key != "energy")
    frame = sim.frames[-2 if key == "energy" else 2]
    amount = "150/120" if key == "energy" else "0/20"
    frame.fields[key] = "1 " + amount
    frame.tokens[key] = [("1", frame.box(1080, 370, 11, 31)), (amount, frame.box(1092, 370, 62, 31))]
    with pytest.raises(Takeover, match="UnclearBossReading"):
        boss.visit(sim.ctx, boss.Options("triple" if triple else "single", True))
    assert "fill" not in sim.calls and sim.ctx.receipt("attempts").status == "observed"
    assert bool(sim.state.pending) == (key == "energy")


@pytest.mark.parametrize(
    "key", ["attempts", "damage", "column1", "column2", "column3", "row1", "row2", "row3"]
)
def test_unmatched_number_must_not_be_dropped_from_score_or_attempts(key):
    triple = key.startswith(("column", "row"))
    sim = service(count=3 if triple else 1)
    frame = next(f for f in sim.frames if key in f.fields)
    old = frame.fields[key]
    frame.fields[key] = "9 " + old
    frame.tokens[key] = [("9", frame.box(100, 350)), (old, frame.box(160, 350))]
    with pytest.raises(Takeover, match="UnclearBossReading"):
        boss.visit(sim.ctx, boss.Options("triple" if triple else "single"))
    assert sim.state.foreground[TASK] == 30
    if key == "attempts":
        assert not sim.state.pending and "prepare" not in sim.calls
    else:
        assert sim.state.pending and sim.ctx.receipt("attempts").status == "observed"
