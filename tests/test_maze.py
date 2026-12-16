"""Only a confirmed ordinary room can debit a lamp. Cycle rewards have their own receipt."""

from datetime import timedelta

import pytest

from sw_core import maze
from sw_core.contracts import LedgerError, Takeover
from tests.memory import active_ticket
from tests.test_arena import NOW, Frame, Simulation, workflow


def screen(kind, width=1280, lamps=5, energy=120, points="0+20/80"):
    f = Frame(workflow("maze"), kind, width)
    b = f.box
    if kind == "world":
        f.set("entry", b(518, 211, 235, 52))
    if kind == "entering":
        f.set("confirm", b(448, 398, 170, 72))
    if kind == "board":
        lights = [b(500 + i * 62, 62, 32, 42) for i in range(5)]
        f.set("lamp_on", *lights[:lamps]).set("lamp_off", *lights[lamps:])
        done = b(191, 258, 87, 83)
        f.set("done", done).set("open", done, b(307, 258, 87, 83)).set("prize", b(687, 650, 94, 56))
        f.fields["energy"] = f"{energy}/90"
    if kind == "room":
        f.set("battle", b(858, 562, 147, 50)).set("speed", b(214, 505, 293)).set("easy", b(929, 169))
        f.set("speed_info", b(199, 578, 413))
        f.fields["points"] = points
    if kind == "ready":
        f.set("speed_info", b(155, 584)).set("bolt", b(1074, 459, 36, 50)).set("start", b(1062, 515, 124, 45))
        f.set("team", *(b(45 + i * 112, 166) for i in range(5)))
        f.fields["cost"] = "5"
    if kind == "manual":
        f.set("manual", b(150, 607))
    if kind == "chest":
        f.tokens["sets"] = [
            ("韧性", b(453, 259, 59, 32)),
            ("应报", b(610, 259, 58, 32)),
            ("暴走", b(768, 257, 59, 35)),
        ]
    if kind == "rune":
        f.set("rune_x", b(863, 163, 70, 66))
        f.tokens["reward_set"] = [("精巧的暴走符文(2)", b(497, 178, 280, 42))]
    if kind == "locked_cycle":
        f.set("reward_title", b(578, 25, 120, 35)).set("legacy_lock", b(400, 160, 480, 33))
        f.set("room_x", (width - 67, 27, 46, 40))
    if kind in {"cycle", "awarded"}:
        f.fields.update(period="2026.12.10~2026.12.23", personal="个人贡献度:320/300")
        f.tokens["legacy"] = [("太古遗产宝箱", b(419, 350, 150, 30))]
        f.set("claim" if kind == "cycle" else "taken", b(832, 341, 69, 48))
    return f


def simulation(frames, *, reserve=30, pool="normal", size=10):
    batch = active_ticket(NOW, "owner", pool=pool, size=size)
    return Simulation("maze", "GuildMaze", frames, batch=batch, reserve=reserve)


def run_frames(width=1280, energy=120, **kw):
    frames = [
        screen(k, width, energy=energy)
        for k in (
            "world",
            "entering",
            "board",
            "room",
            "ready",
            "manual",
            "automatic",
            "won",
            "chest",
            "rune",
        )
    ]
    frames.extend(
        [
            screen("room", width, points="20+20/80"),
            screen("board", width, lamps=4, energy=energy - 5),
            screen("world", width),
        ]
    )
    return simulation(frames, **kw)


OPTIONS = maze.Options(1, "speed,delay", "skip", ("violent", "swift"), chest_policy="order")


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("pool", ["normal", "dimension", None])
def test_manual_chest_ends_the_visit_without_claim_or_outstanding_input(width, pool):
    sim = run_frames(width, pool=pool or "normal")
    if not pool:
        sim = Simulation("maze", "GuildMaze", sim.frames)
    sim.ctx.save(foreground={"GuildMaze": 5})
    options = maze.Options(1, "speed", claim_cycle=True, reserve_per_lamp=5)
    # A manual decision does not depend on reading the three set names.
    sim.frames[8].tokens.clear()
    assert options.chest_policy == "manual" and options.selection() == (("speed",), ())
    with pytest.raises(Takeover, match="ManualMazeChest"):
        maze.visit(sim.ctx, options)
    assert sim.calls[-1] == "award" and sim.frames[0].kind == "chest"
    assert not {"choose", "keep", "leave", "rewards"}.intersection(sim.calls)
    receipt = sim.ctx.receipt("lamps")
    assert receipt.status == "manual_chest"
    assert receipt.values == dict(left=5, spent=0, previous=120, cost=5)
    assert not sim.state.pending and sim.state.foreground == {"GuildMaze": 5}
    assert sim.state.front_spent == (5 if pool == "normal" else 0)
    assert sim.state.possible_credit == (pool == "normal")
    sim.state.require_reconciled()

    # The player chose the reward. A new visit re-reads the lamps and
    # releases only the verified reservation, without charging twice.
    sim.frames = [screen("world", width), screen("board", width, lamps=4, energy=115), screen("world", width)]
    ctx = sim.resume()
    assert maze.visit(ctx, maze.Options(1, "speed", reserve_per_lamp=5)) == ctx.midnight
    assert ctx.receipt("lamps").values == dict(left=4, spent=1)
    assert ctx.receipt("lamps").status == "observed"
    assert sim.calls.count("launch") == 1 and not sim.state.foreground
    assert sim.state.front_spent == (5 if pool == "normal" else 0)


def test_manual_chest_ignores_saved_order_but_requires_a_debit_before_another_launch():
    sim = run_frames()
    options = maze.Options(2, "speed", rune_order=("violent", "left"))
    with pytest.raises(Takeover, match="ManualMazeChest"):
        maze.visit(sim.ctx, options)
    assert "choose" not in sim.calls
    sim.frames = [screen("world"), screen("board", lamps=5)]
    with pytest.raises(Takeover, match="UnconfirmedMazeDebit"):
        maze.visit(sim.resume(), options)
    assert sim.calls.count("launch") == 1 and sim.calls[-1] == "locate" and not sim.state.pending


def test_defeat_cannot_trigger_manual_handover_or_clear_an_unconfirmed_launch():
    sim = run_frames()
    sim.frames[7] = screen("lost")
    with pytest.raises(Takeover, match="UnconfirmedMazeResult"):
        maze.visit(sim.ctx, maze.Options(1, "speed"))
    assert sim.state.pending and not sim.ctx.receipt("lamps") and "award" not in sim.calls


def test_order_without_any_matching_set_does_not_authorize_a_position():
    sim = run_frames()
    sim.frames[8].tokens["sets"][-1] = ("忍耐", (768, 257, 59, 35))
    with pytest.raises(Takeover, match="ManualMazeChest"):
        maze.visit(sim.ctx, OPTIONS)
    assert sim.calls[-1] == "award" and not sim.state.pending
    assert sim.ctx.receipt("lamps").status == "manual_chest"


@pytest.mark.parametrize(
    "order,policy",
    [((), "order"), (("swift", "swift"), "order"), (("unknown",), "order"), (("will",), "unknown")],
)
def test_invalid_automatic_policy_rejected_before_launch(order, policy):
    sim = run_frames()
    with pytest.raises(Takeover):
        maze.visit(sim.ctx, maze.Options(1, "speed", rune_order=order, chest_policy=policy))
    assert not sim.calls and not sim.state.pending


def test_drag_order_can_prefer_a_position_over_a_matching_set():
    sim = run_frames()
    sim.frames[9].tokens["reward_set"] = [("应报符文(2)", (497, 178, 280, 42))]
    options = maze.Options(1, "speed", rune_order=("middle", "violent"), chest_policy="order")
    assert maze.visit(sim.ctx, options) == sim.ctx.midnight
    assert sim.restricted["choose"][0] == 604 and sim.calls.count("keep") == 1
    assert sim.ctx.receipt("lamps").status == "won" and not sim.state.pending


@pytest.mark.parametrize("width", [1280, 1680])
def test_lamps_team_choice_and_reservations(width):
    sim = run_frames(width, energy=107)
    assert maze.visit(sim.ctx, OPTIONS) == sim.ctx.midnight
    assert sim.calls == [
        "map",
        "locate",
        "enter",
        "inspect",
        "prepare",
        "launch",
        "enable",
        "wait",
        "award",
        "choose",
        "keep",
        "cancel",
        "leave",
    ]
    assert sim.restricted["inspect"] == (301 + (width - 1280) // 2, 253, 99, 93)
    x, y, w, h = sim.restricted["choose"]
    assert (x + w // 2 - width // 2, y + h // 2 + sim.spec.commands["choose"].offset[1]) == (157, 229)
    assert sim.ctx.receipt("lamps").values == dict(
        before=5, left=4, spent=1, cost=5, energy=102, previous=107, gain=20
    )
    assert sim.state.pending is None and sim.state.batch.ticket == "owner"


def test_protect_other_lane_and_boss_even_on_the_last_five_energy():
    sim = run_frames(energy=106)
    sim.frames[5:] = [screen("room"), screen("board"), screen("island")]
    due = maze.visit(sim.ctx, OPTIONS)
    assert due == NOW + timedelta(minutes=45)
    assert sim.calls[-3:] == ["cancelReady", "cancel", "leave"]
    assert not sim.state.pending and not sim.ctx.receipt("lamps")
    sim = run_frames(energy=35, pool="dimension")
    assert maze.visit(sim.ctx, OPTIONS) == sim.ctx.midnight
    assert "launch" in sim.calls


@pytest.mark.parametrize("policy", ["stop", "skip"])
@pytest.mark.parametrize("risk", ["test", "protected", "unknown", "cleared", "both", "locked", "difficulty"])
def test_unsafe_room_never_gets_a_prepare_or_start(policy, risk):
    board = screen("board")
    room = screen("locked" if risk == "locked" else "room")
    if risk in ("test", "protected"):
        room.set(risk, room.box(823, 511))
    if risk == "unknown":
        room.set("speed")
    if risk == "cleared":
        room.fields["points"] = "30/30"
    if risk == "both":
        room.set("delay", room.box(200, 523))
    if risk == "difficulty":
        room.set("easy")
    sim = simulation([screen("world"), board, room, board, screen("island")])
    config = maze.Options(1, "speed", policy, "left")
    if policy == "stop":
        with pytest.raises(Takeover, match="UnsafeMazeRoom"):
            maze.visit(sim.ctx, config)
    else:
        assert maze.visit(sim.ctx, config) == NOW + timedelta(minutes=45)
    assert sim.calls[-1] == "leave" and "prepare" not in sim.calls and "launch" not in sim.calls
    assert sim.calls.count("inspect") == 1 and not sim.state.pending


@pytest.mark.parametrize("risk", ["off_order", "missing", "duplicate", "misaligned"])
def test_five_consistent_lamp_slots_are_required(risk):
    f = screen("board", lamps=3)
    on, off = f.rects["lamp_on"], f.rects["lamp_off"]
    if risk == "off_order":
        on[0], off[0] = off[0], on[0]
    if risk == "duplicate":
        on[1] = on[0]
    if risk == "missing":
        off.pop()
    if risk == "misaligned":
        off[0] = f.box(686, 126, 32, 42)
    with pytest.raises(Takeover):
        maze._lamps(f.view(), f.spec.catalog)


@pytest.mark.parametrize("risk", ["debit", "progress", "rule", "cost", "team", "defeat", "choice", "changed"])
def test_unverified_fight_has_no_success_receipt(risk):
    sim = run_frames()
    if risk == "debit":
        sim.frames[11] = screen("board", lamps=5)
    if risk == "progress":
        sim.frames[10].fields["points"] = "0+20/80"
    if risk == "rule":
        sim.frames[4].set("speed_info").set("delay_info", (57, 608, 50, 33))
    if risk == "cost":
        sim.before["launch"] = lambda f: f.fields.update(cost="6")
    if risk == "team":
        sim.frames[4].rects["team"].pop()
    if risk == "defeat":
        sim.frames[7] = screen("lost")
    if risk == "choice":
        sim.frames[8].tokens["sets"].pop()
    if risk == "changed":
        sim.before["choose"] = lambda f: f.tokens["sets"].reverse() or f.tokens["sets"].pop()
    with pytest.raises(Takeover):
        maze.visit(sim.ctx, OPTIONS)
    assert sim.ctx.receipt("lamps") is None
    if risk in {"team", "rule"}:
        assert not sim.state.pending and "launch" not in sim.calls
    else:
        assert sim.state.pending
        with pytest.raises(LedgerError):
            sim.resume()


@pytest.mark.parametrize(
    "lane,energy,valid",
    [
        ("normal", 107, True),
        ("normal", 113, True),
        ("normal", 42, False),
        ("normal", 43, True),
        ("single", 114, False),
        ("dimension", 107, False),
        ("single", 115, True),
        ("single", 107, False),
    ],
)
def test_energy_charge_requires_known_amounts(lane, energy, valid):
    sim = run_frames(pool="dimension" if lane == "dimension" else "normal")
    if lane == "single":
        sim = Simulation("maze", "GuildMaze", sim.frames)
    sim.frames[11].fields["energy"] = f"{energy}/90"
    if valid:
        assert maze.visit(sim.ctx, OPTIONS) == sim.ctx.midnight
        assert sim.ctx.receipt("lamps").values["energy"] == energy
        if lane == "normal":
            assert sim.state.paid_floor == 1 + (115 - energy + 7) // 8
    else:
        with pytest.raises(Takeover):
            maze.visit(sim.ctx, OPTIONS)
        assert sim.state.pending and not sim.ctx.receipt("lamps")


def test_five_lamps_and_cycle_check_are_independent():
    frames = [screen("world"), screen("board")]
    for i in range(5):
        frames.extend(
            [screen("room"), screen("ready"), screen("won"), screen("board", lamps=4 - i, energy=115 - 5 * i)]
        )
    frames.extend([screen("cycle"), screen("awarded"), screen("board", lamps=0), screen("world")])
    sim = simulation(frames, pool="dimension")
    assert maze.visit(sim.ctx, maze.Options(5, "speed", claim_cycle=True)) == sim.ctx.midnight
    assert sim.calls.count("launch") == 5 and sim.calls.count("collect") == 1
    assert sim.ctx.receipt("lamps").values["spent"] == 5
    assert sim.ctx.receipt("legacy").values["points"] == 320
    sim.frames = [screen("world"), screen("board"), screen("cycle")]
    with pytest.raises(Takeover, match="LegacyAlreadyCollected"):
        maze.visit(sim.resume(), maze.Options(claim_cycle=True))
    sim.frames = [screen("world"), screen("board"), screen("cycle")]
    sim.frames[-1].fields["period"] = "2026.12.11~2026.12.24"
    with pytest.raises(Takeover, match="OverlappingLegacyPeriod"):
        maze.visit(sim.resume(), maze.Options(claim_cycle=True))
    assert sim.calls.count("collect") == 1


@pytest.mark.parametrize("bad", ["score", "period", "label", "button", "unconfirmed", "next", "wrong_status"])
def test_period_proof_and_same_row_claim(bad):
    f, after = screen("cycle"), screen("awarded")
    if bad == "score":
        f.fields["personal"] = "个人分数299/300"
    if bad == "period":
        f.fields["period"] = "2026.12.09~2026.12.23"
    if bad == "label":
        f.tokens["legacy"] = []
    if bad == "button":
        f.set("claim", f.box(827, 483))
    if bad == "unconfirmed":
        after.set("taken")
    if bad == "next":
        after.fields["period"] = "2026.12.11~2026.12.24"
    if bad == "wrong_status":
        f.set("taken", f.box(828, 342))
    no_claim = bad in {"score", "button"}
    sim = simulation(
        [
            screen("world"),
            screen("board", lamps=0),
            f,
            *([] if no_claim else [after]),
            screen("board"),
            screen("world"),
        ]
    )
    if no_claim:
        assert maze.visit(sim.ctx, maze.Options(claim_cycle=True)) == sim.ctx.midnight
    else:
        with pytest.raises(Takeover):
            maze.visit(sim.ctx, maze.Options(claim_cycle=True))
    assert ("collect" in sim.calls) == (bad in {"unconfirmed", "next"})
    receipt = sim.ctx.receipt("legacy")
    if no_claim:
        assert receipt.status == "observed" and receipt.values["points"] == (299 if bad == "score" else 320)
    else:
        assert receipt is None
    assert "launch" not in sim.calls


def test_maze_disabled_unselected_and_depleted():
    sim = simulation([screen("world"), screen("board", lamps=0), screen("world")])
    assert maze.visit(sim.ctx, maze.Options()) == sim.ctx.midnight
    for config in (
        maze.Options(1),
        maze.Options(6, "speed", "skip", "will"),
        maze.Options(1, "unknown", "skip", "left"),
    ):
        with pytest.raises(Takeover):
            maze.visit(sim.ctx, config)
    assert sim.calls == []
    assert maze.visit(sim.ctx, OPTIONS) == sim.ctx.midnight
    assert sim.calls == ["map", "locate", "leave"]


def test_observation_can_progress_to_claim_but_not_regress():
    options = maze.Options(claim_cycle=True)
    first = screen("cycle")
    first.fields["personal"] = "个人分数299/300"
    sim = simulation([screen("world"), screen("board"), first, screen("board"), screen("world")])
    maze.visit(sim.ctx, options)
    assert sim.ctx.receipt("legacy").status == "observed"
    regressed = screen("cycle")
    regressed.fields["personal"] = "个人分数287/300"
    sim.frames = [screen("world"), screen("board"), regressed]
    with pytest.raises(Takeover, match="LegacyProgressRegressed"):
        maze.visit(sim.resume(), options)
    sim.frames = [
        screen("world"),
        screen("board"),
        screen("cycle"),
        screen("awarded"),
        screen("board"),
        screen("world"),
    ]
    maze.visit(sim.resume(), options)
    assert sim.calls.count("collect") == 1 and sim.state.receipts["GuildMaze"]["legacy"].status == "claimed"


def test_player_spending_counts_against_authorized_daily_limit():
    sim = simulation([screen("world"), screen("board", lamps=3), screen("world")])
    assert maze.visit(sim.ctx, maze.Options(2, "speed", "stop", "left")) == sim.ctx.midnight
    assert "inspect" not in sim.calls and not sim.state.pending
    sim = simulation(
        [
            screen("world"),
            screen("board", lamps=4),
            screen("room"),
            screen("ready"),
            screen("won"),
            screen("board", lamps=3, energy=115),
            screen("world"),
        ]
    )
    assert maze.visit(sim.ctx, maze.Options(2, "speed", "stop", "left")) == sim.ctx.midnight
    assert sim.calls.count("launch") == 1 and sim.ctx.receipt("lamps").values["spent"] == 2


@pytest.mark.parametrize(
    "title", ["暴走变换石", "暴走变換石", "暴走精炼石", "精巧的暴走变换石", "暴走的精炼石", "暴走符文（6）"]
)
@pytest.mark.parametrize("width", [1280, 1680])
def test_complete_set_name_and_energy_drops(width, title):
    sim = run_frames(width)
    sim.frames[9].tokens["reward_set"] = [(title, sim.frames[9].box(497, 178, 280, 42))]
    sim.frames[11].fields["energy"] = "119/90"
    maze.visit(sim.ctx, OPTIONS)
    assert "keep" in sim.calls and sim.state.pending is None
    assert sim.ctx.receipt("lamps").values["left"] == 4
    assert sim.state.possible_credit and sim.state.front_spent == 5 and sim.state.paid_floor == 1


def test_maze_drop_without_repeat_ticket():
    sim = Simulation("maze", "GuildMaze", run_frames().frames)
    sim.frames[11].fields["energy"] = "120/90"
    maze.visit(sim.ctx, OPTIONS)
    assert not sim.state.pending and sim.ctx.receipt("lamps").values["cost"] == 5


@pytest.mark.parametrize(
    "reward",
    ["覆灭符文(2)", "迅速变换石", "暴走者精炼石", "暴变换石", "暴走精炼石残片", "意志精炼石", "暴走符文(7)"],
)
def test_chest_result_must_match_the_selected_set(reward):
    sim = run_frames()
    sim.frames[9].tokens["reward_set"] = [(reward, (497, 178, 280, 42))]
    with pytest.raises(Takeover, match="UnconfirmedRuneSet"):
        maze.visit(sim.ctx, OPTIONS)
    assert sim.state.pending and "keep" not in sim.calls


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("final,valid", [(94, False), (102, True)])
def test_one_remaining_repeat_charge_cannot_explain_two_lamps(restart, final, valid):
    first = [
        screen("world"),
        screen("board"),
        screen("room"),
        screen("ready"),
        screen("won"),
        screen("board", lamps=4, energy=107),
    ]
    second = [
        screen("room"),
        screen("ready"),
        screen("won"),
        screen("board", lamps=3, energy=final),
        screen("world"),
    ]
    batch = active_ticket(NOW, "last", progress=9)
    sim = Simulation("maze", "GuildMaze", first + ([screen("world")] if restart else second), batch=batch)
    ctx = sim.ctx
    if restart:
        maze.visit(ctx, OPTIONS)
        assert sim.state.paid_floor == 10
        sim.frames = [screen("world"), screen("board", lamps=4, energy=107), *second]
        ctx = sim.resume()
    options = maze.Options(2, "speed", "stop", "left")
    if valid:
        maze.visit(ctx, options)
        assert not sim.state.pending
    else:
        with pytest.raises(Takeover, match="UnverifiedEnergy"):
            maze.visit(ctx, options)
        assert sim.state.pending
    assert sim.state.paid_floor == 10 and sim.state.batch == batch
    assert ctx.receipt("lamps").values["spent"] == (2 if valid else 1)


def test_boss_and_maze_share_one_paid_floor_across_restarts(tmp_path):
    from sw_core import boss
    from sw_core.foreground import Visit
    from sw_core.state import Ledger, StateStore
    from tests.test_boss import fight_frames

    ticket = active_ticket(NOW, "last", progress=9)
    store = StateStore(tmp_path, "interleaved")
    store.save(Ledger(0, ticket, None, 0, foreground={"WorldBoss": 30}))
    rounds = fight_frames(energy=160)
    rounds[-2].fields["energy"] = "142/120"
    sim = Simulation("boss", "WorldBoss", rounds)
    ctx = Visit(sim, "boss", "WorldBoss", store, sim.ctx.policy, NOW)
    ctx.panel.go = lambda _: None
    boss.visit(ctx, boss.Options())
    assert store.read().paid_floor == 10
    sim = run_frames()
    sim.frames[11].fields["energy"] = "107/90"
    ctx = Visit(sim, "maze", "GuildMaze", StateStore(tmp_path, "interleaved"), sim.ctx.policy, NOW)
    ctx.panel.go = lambda _: None
    with pytest.raises(Takeover, match="UnverifiedEnergy"):
        maze.visit(ctx, OPTIONS)
    assert store.read().pending and store.read().batch == ticket
