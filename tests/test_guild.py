"""Guild PvE is window-only until real attack and settlement samples exist."""

from dataclasses import replace
from datetime import timedelta

import pytest

from sw_core import guild
from sw_core.contracts import Takeover
from sw_core.guild_pve import Duel, NpcOptions, Round, SubjugationOptions, Window
from tests.test_arena import NOW, Frame, Simulation, workflow


def screen(kind, width=1280):
    frame = Frame(workflow("guild"), kind, width)

    def pin(key, x, y):
        frame.set(key, frame.box(x - 28, y - 15))

    if kind == "world":
        pin("island", 605, 181)
        pin("slime", 442, 118)
        frame.fields["entry"] = "决战之岛"
    if kind == "choice":
        pin("npc", 262, 182)
        pin("second", 640, 182)
        pin("third", 1014, 182)
        pin("badge", 259, 404)
        pin("live", 147, 232)
        frame.set("dismiss_key", (width - 90, 642, 45, 44))
    if kind == "board":
        frame.set("sword", *(frame.box(x - 28, 71) for x in (595, 640, 685)))
        pin("outpost", 628, 469)
        frame.fields.update(window="02小时 37分 16秒", opponent="3")
    if kind == "preview":
        pin("first_round", 391, 534)
        pin("second_round", 860, 534)
        pin("attack", 640, 645)
        pin("preview_x", 1122, 124)
        frame.set("news_close", *frame.rects["preview_x"])
    if kind == "prompt":
        pin("yes", 527, 434)
    if kind == "closed":
        pin("disabled", 640, 426)
        frame.fields["begins"] = "开启时间：2026-12-26 06:00"
    if kind in ("board", "closed"):
        frame.set("back", (width - 90, 653, 45, 44))
    return frame


def simulate(*, width=1280, preview=False, closed=False):
    route = ["world", "choice", "board"]
    if preview:
        route += ["preview", "board"]
    if closed:
        route = ["world", "prompt", "closed"]
    task = "GuildSubjugation" if closed else "GuildNPC"
    return Simulation("guild", task, [screen(kind, width) for kind in route + ["world"]])


@pytest.mark.parametrize(
    "opts",
    [
        NpcOptions("battle", "", 3),
        NpcOptions("battle", "1,1", 1),
        NpcOptions("battle", "03", 1),
        NpcOptions("battle", "-1", 1),
        NpcOptions("battle", "３", 1),
        NpcOptions("preview", "1,", 0),
        NpcOptions("battle", "1", True),
        NpcOptions("battle", "1", 4),
        NpcOptions("pvp", "1", 1),
    ],
)
def test_policy_errors_stop_before_map(opts):
    sim = simulate()
    with pytest.raises(Takeover):
        guild.npc(sim.ctx, opts)
    assert not sim.calls and not sim.state.receipts


@pytest.mark.parametrize(
    ("options", "status"),
    [
        (NpcOptions(), "observed"),
        (NpcOptions("battle", "3", 3), "uncalibrated"),
        (NpcOptions("battle", "3", 0), "limited"),
        (NpcOptions("preview", "1,3"), "unavailable"),
    ],
)
def test_window_does_not_authorize_a_fight_or_substitute_targets(options, status):
    sim = simulate()
    assert guild.npc(sim.ctx, options) == sim.ctx.midnight
    receipt = sim.ctx.receipt("attempts")
    assert receipt.status == status
    assert receipt.values == {"spent": 0, "left": 3, "ends": int(NOW.timestamp()) + 2 * 3600 + 37 * 60 + 16}
    assert sim.calls == ["map", "locate", "opponents", "leave"]
    assert not sim.state.pending
    assert all(step.control != sim.spec.signals["attack"] for step in sim.spec.commands.values())


@pytest.mark.parametrize("width", [1280, 1680])
def test_preview_uses_only_the_named_outpost_and_the_local_close_key(width):
    sim = simulate(width=width, preview=True)
    x, y, w, h = sim.frames[2].rects["outpost"][0]
    guild.npc(sim.ctx, NpcOptions("preview", "3"))
    assert sim.restricted["inspect"] == (x - 6, y - 6, w + 12, h + 12)
    assert sim.calls[-3:] == ["inspect", "dismiss", "leave"]
    assert sim.ctx.receipt("attempts").status == "preview"
    assert sim.ctx.receipt("attempts").values["target"] == 3


@pytest.mark.parametrize("change", ["extra", "moved", "missing", "forbidden", "two_rounds", "attack"])
def test_no_dismissal_through_foreign_or_ambiguous_overlay(change):
    sim = simulate(width=1680, preview=True)
    preview = sim.frames[3]
    if change == "extra":
        preview.rects["news_close"].append(preview.box(986, 96))
    elif change == "moved":
        preview.set("news_close", preview.box(986, 96))
    elif change == "missing":
        preview.rects.pop("preview_x")
    elif change == "forbidden":
        preview.set("danger", preview.box(512, 9))
    elif change == "two_rounds":
        preview.rects.pop("second_round")
    else:
        preview.rects.pop("attack")
    with pytest.raises(Takeover):
        guild.npc(sim.ctx, NpcOptions("preview", "3"))
    assert sim.calls[-1] == "inspect" and not sim.state.receipts


@pytest.mark.parametrize("change", ["danger", "swapped", "badge", "duplicate", "changed_live"])
def test_neighbouring_pvp_cards_are_never_targeted(change):
    sim = simulate()
    f = sim.frames[1]
    if change == "danger":
        sim.before["opponents"] = lambda view: view.set("danger", view.box(488, 10))
    elif change == "swapped":
        f.rects["npc"], f.rects["second"] = f.rects["second"], f.rects["npc"]
    elif change == "badge":
        f.rects["badge"] = f.rects["third"]
    elif change == "duplicate":
        f.rects["badge"].append(f.box(630, 362))
    else:
        sim.before["opponents"] = lambda view: view.rects.pop("live")
    with pytest.raises(Takeover):
        guild.npc(sim.ctx, NpcOptions())
    assert "opponents" not in sim.calls and not sim.state.receipts


def test_missing_bright_swords_are_never_counted_as_spent():
    sim = simulate()
    sim.frames[2].rects["sword"].pop()
    assert guild.npc(sim.ctx, NpcOptions("battle", "3", 3)) == sim.ctx.midnight
    assert sim.ctx.receipt("window").status == "uncalibrated"
    assert not sim.ctx.receipt("attempts") and sim.calls[-1] == "leave"


@pytest.mark.parametrize("change", ["opponent", "sword", "danger", "clock", "exit"])
def test_inspection_requires_the_same_target_and_ticket_evidence(change):
    sim = simulate(preview=True)
    if change == "opponent":
        sim.before["inspect"] = lambda f: f.fields.update(opponent="4")
    elif change == "sword":
        sim.before["inspect"] = lambda f: f.rects["sword"].pop()
    elif change == "clock":
        sim.frames[2].fields["window"] = "27小时00分00秒"
    elif change == "danger":
        sim.before["inspect"] = lambda f: f.set("danger", f.box(488, 10))
    else:
        sim.before["leave"] = lambda f: f.rects["sword"].pop()
    with pytest.raises(Takeover):
        guild.npc(sim.ctx, NpcOptions("preview", "3"))
    assert not sim.state.receipts
    if change != "exit":
        assert "inspect" not in sim.calls


def test_no_battle_authorization_without_calibrated_evidence_and_limits():
    catalog = workflow("guild").catalog
    base = Window(NOW.date().isoformat(), NOW + timedelta(hours=2), 3, (3, 4))
    duel = Duel(base, 3)
    options = NpcOptions("battle", "3,4", 3)
    assert not duel.permitted(options, catalog, NOW, used=0)
    assert not SubjugationOptions("battle").permitted(catalog)
    # An erroneous flag alone cannot make the workflow execute an attack.
    sim = simulate()
    sim.ctx.panel.catalog = {**catalog, "battle_calibrated": True}
    with pytest.raises(Takeover, match="MissingNpcBattleEvidence"):
        guild.npc(sim.ctx, options)
    assert sim.calls == ["map", "locate", "opponents"]
    sim = simulate(closed=True)
    sim.ctx.panel.catalog = {**catalog, "subjugation_calibrated": True}
    with pytest.raises(Takeover, match="MissingSubjugationBattleEvidence"):
        guild.subjugation(sim.ctx, SubjugationOptions("battle"))
    assert not sim.calls


def test_two_rounds_and_exactly_one_sword_are_both_necessary():
    catalog = workflow("guild").catalog
    base = Window(NOW.date().isoformat(), NOW + timedelta(hours=2), 3, (3, 4))
    after = replace(base, swords=2)
    challenge = Duel(base, 3)
    one, two = Round(3, 1, "won"), Round(3, 2, "draw")
    for outcomes, board in [
        ([one], after),
        ([two, one], after),
        ([one, Round(4, 2, "won")], after),
        ([one, Round(3, 2, "unknown")], after),
        ([one, two], base),
        ([one, two], replace(after, swords=1)),
        ([one, two], replace(after, day="2026-12-17")),
    ]:
        with pytest.raises(Takeover):
            challenge.settlement(outcomes, board, catalog)


@pytest.mark.parametrize("width", [1280, 1680])
def test_closed_window_is_reused_until_its_actual_opening(width):
    sim = simulate(width=width, closed=True)
    expected = NOW.replace(day=26, hour=6, minute=0)
    assert guild.subjugation(sim.ctx, SubjugationOptions("battle")) == expected
    assert sim.ctx.receipt("opening").status == "closed"
    assert guild.subjugation(sim.ctx, SubjugationOptions()) == expected
    assert sim.calls == ["map", "check", "enter", "exit"]


@pytest.mark.parametrize("value", ["", "2026-12-32 02:00", "2027-01-10 16:00", "2026-12-15 12:00"])
def test_unconfirmed_subjugation_date_never_sets_an_opening(value):
    sim = simulate(closed=True)
    sim.frames[2].fields["begins"] = "开启时间：" + value
    with pytest.raises(Takeover):
        guild.subjugation(sim.ctx, SubjugationOptions())
    assert not sim.state.receipts and "exit" not in sim.calls


@pytest.mark.parametrize(
    "mutation", ["timezone", "negative_used", "invalid_num", "empty", "foreign_day", "upcoming"]
)
def test_invalid_or_stale_window_cannot_issue_a_permit(mutation):
    catalog = workflow("guild").catalog
    w = Window(NOW.date().isoformat(), NOW + timedelta(hours=1), 3, (3, 4))
    target, used = 3, 0
    if mutation == "timezone":
        w = replace(w, due=w.due.replace(tzinfo=None))
    elif mutation == "negative_used":
        used = -1
    elif mutation == "invalid_num":
        target = True
    elif mutation == "empty":
        w = replace(w, opponents=())
    elif mutation == "foreign_day":
        w = replace(w, day="2026-12-15")
    else:
        w = replace(w, due=NOW + timedelta(days=2))
    with pytest.raises(Takeover):
        Duel(w, target).permitted(NpcOptions("battle", "3", 3), catalog, NOW, used=used)


def test_unverified_guild_read_never_triggers_a_preview():
    from msgspec.structs import replace as replace_spec

    sim = simulate(preview=True)
    reads = sim.spec.reads
    guarded = {**reads, "opponent": replace_spec(reads["opponent"], calibrated=False)}
    sim.ctx.panel.spec = replace_spec(sim.spec, reads=guarded)
    with pytest.raises(Takeover, match="UncalibratedGuildField"):
        guild.npc(sim.ctx, NpcOptions("preview", "3"))
    assert "inspect" not in sim.calls and not sim.state.receipts
