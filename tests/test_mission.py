"""Mission scenarios use the shipping localized parser, real visit receipts and synthetic observations."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import msgspec
import pytest

from sw_core.contracts import LedgerError, Policy, Takeover
from sw_core.foreground import Visit
from sw_core.mission import Options, rewards, visit
from sw_core.resources import BUNDLE, Workflow
from sw_core.state import Ledger

NOW = datetime(2026, 11, 4, 17, tzinfo=timezone(timedelta(hours=8)))
NAMES = {
    "login": "一天的开始",
    "enhance": "符文强化天天做",
    "summon": "召唤师的本分",
    "friends": "分享友情",
    "arena": "真刀实枪的胜负",
    "story": "剧情探访",
    "essence": "火焰征服者",
    "luck_one": "阿美利亚的幸运Ⅰ",
    "luck_two": "阿美利亚的幸运Ⅱ",
    "guild": "执行公会任务",
}


def workflow():
    def fragment(key):
        return json.loads((BUNDLE / "manifest" / key).read_bytes())["activities"]["mission"]

    base, language = fragment("mission.json"), fragment("zh_cn/mission.json")
    base["catalog"].update(language.pop("catalog"))
    return msgspec.convert(base | language, type=Workflow)


class Memory:
    ledger = Ledger(0, None, None, 0)

    def read(self):
        return self.ledger

    def save(self, ledger):
        assert self.ledger.revision == ledger.revision
        raw = msgspec.json.encode(msgspec.structs.replace(ledger, revision=ledger.revision + 1))
        self.ledger = msgspec.json.decode(raw, type=Ledger)
        return self.ledger


class Board:
    def __init__(self, width=1280, issue=None):
        self.width, self.issue = width, issue
        self.spec = workflow()
        self.catalog = self.spec.catalog
        self.target = self.catalog["targets"]
        self.scene = "island"
        self.progress = dict.fromkeys(self.target, 0)
        self.progress.update(login=1, story=6)
        self.order = list(self.target)
        self.log, self.claimed, self.checks = [], set(), 0
        self.selected = False
        self.points, self.offset = 0, 0
        self.focus = ""
        self.stock, self.wallet = 7, 10001

    def go(self, page):
        assert page == "home"

    def view(self, scene):
        assert self.scene == scene
        return self

    def items(self, field):
        widen = self.width - 1280
        pairs = []
        if field == "item_name":
            candidates = [(self.match(field), (735 + widen, 15, 255, 35))]
            return candidates * (2 if self.issue == "duplicate_item" else 1)
        if field == "score":
            pairs = [(f"{self.points}/100", (510 + widen // 2, 234, 100, 22))]
        if field == "tier":
            state = (
                "完成" if self.checks == 5 else "领取奖励" if self.points // 20 > self.checks else "进行中"
            )
            pairs = [(state, (1065 + widen * 4 // 5, 280, 100, 24))]
        if field in {"names", "states"}:
            for i, k in enumerate(self.order[self.offset : self.offset + 4]):
                current, total = self.progress[k], self.target[k]
                name, y = NAMES[k], 384 + 81 * i
                if k not in self.claimed:
                    name += f"（{current}/{total}）"
                status = "完成" if k in self.claimed else "收取" if current == total else "现在就去"
                if field == "states":
                    pairs.append((status, (1060 + widen * 4 // 5, y, 107, 27)))
                elif k != self.issue:
                    pairs.append((name, (150 + widen // 4, y, 298, 29)))
        return [(self.spec.reads[field].parse(text), box) for text, box in pairs]

    def match(self, field, box=None):
        level = self.progress["enhance"]
        texts = {
            "dungeon": "通关火之地下城10次(0/10)"
            if self.issue != "wrong_level"
            else "通关火之地下城10次(4/10)",
            "summon": f"召唤3次魔灵({self.progress['summon']}/3)",
            "enhance": "强化1次符文(0/1)",
            "stock": f"持有数量：{self.stock}",
            "draw_cost": "317" if self.selected else "0",
            "rune_cost": "1,049",
            "slots": "101/101" if self.issue == "full" else "1/101",
            "draw_wallet": "123M" if self.issue == "millions" else str(self.wallet),
            "item_name": "强韧的 祝福符文(1)",
            "quote_name": "强韧的 祝福符文（1）",
            "result_name": "+1强韧的祝福符(2)" if self.issue == "swap" else "+1强韧的祝福符(1)",
            "after_name": "+1强韧的祝福符文(1)",
            "rune_wallet": f"{self.wallet:,}",
            "level": "+2" if level or self.issue == "plus_two" else "+1",
        }
        if field in {"stock", "draw_cost", "rune_cost"}:
            assert box is not None
        return self.spec.reads[field].parse(texts[field])

    def boxes(self, key):
        delta = self.width - 1280
        shift = delta // 2
        if key == "checks":
            return [(221 + delta * 3 // 10 + i * (180 + delta // 9), 279, 25, 25) for i in range(self.checks)]
        if key == self.issue or (self.scene == "circle" and not self.selected and key in {"ten", "selected"}):
            return []
        controls = {
            "launch": (580, 492, 120, 28),
            "selected": (281, 46, 149, 148),
            "book": (862, 533, 248, 32),
            "empty": (384, 530, 30, 30),
            "hundred": (439, 536, 134, 32),
            "single": (187, 601, 72, 43),
            "ten": (424, 599, 138, 45),
            "draw_mana": (177, 642, 31, 31),
            "stars": (583, 427, 78, 14),
            "power": (1137, 226, 84, 28),
            "rune_mana": (484, 483, 33, 36),
            "pay": (407, 543, 126, 35),
            "accept": (711, 624, 136, 35),
        }
        x, y, w, h = controls[key]
        if key in {"stars", "book", "power"}:
            shift = delta
        if self.issue == "left" and key == "accept":
            x -= 300
        if self.issue == "misplaced" and key == "pay":
            x += 350
        return [(x + shift, y, w, h)]

    def has(self, key):
        return {"detail": self.scene == "detail", "selected": self.selected}[key]

    def act(self, command, check=None, *, restrict=None):
        transition = self.spec.commands[command]
        assert self.scene == transition.source
        if self.issue == "changed" and command == "draw":
            self.stock -= 1
        if check and not check(self):
            raise Takeover("ChangedFrame")
        self.log.append(command)
        if command in {"show", "row"}:
            x, y, w, h = restrict
            i = (y + h // 2 - 396) // 80
            self.focus = self.order[self.offset + i]
            assert 1050 + (self.width - 1280) * 4 // 5 < x + w < self.width
            if command == "row" and self.issue != "no_claim":
                self.claimed.add(self.focus)
                self.order.remove(self.focus)
                self.order.append(self.focus)
                self.points = min(100, self.points + 15)
        elif command == "tiers":
            self.checks = self.points // 20
        elif command == "forward":
            self.offset = min(6, self.offset + 2)
        elif command == "backward":
            self.offset = max(0, self.offset - 2)
        elif command == "open":
            self.offset = 0
        elif command == "select_book":
            self.selected = True
        elif command == "draw":
            assert self.selected
            self.wallet -= 317
            self.stock -= int(self.issue != "stale")
            self.progress["summon"] += int(self.issue != "no_progress")
        elif command == "pay":
            self.wallet -= 1049 + int(self.issue == "mismatch")
            self.progress["enhance"] += 1
        self.scene = transition.targets[0]
        return self.scene


def context(width=1280, issue=None, store=None, clock=None, now=NOW):
    panel = Board(width, issue)
    fake = SimpleNamespace(manifest=SimpleNamespace(activities={"mission": panel.spec}))
    policy = Policy(20, False, False, 0, False, False, False)
    ctx = Visit(fake, "mission", "DailyMission", store or Memory(), policy, now, clock=clock)
    ctx.panel = panel
    return ctx


@pytest.mark.parametrize("width", [1280, 1558, 1680])
def test_daily_claims_after_full_score_and_reorder(width):
    ctx = context(width)
    panel = ctx.panel
    panel.points, panel.checks = 100, 4
    panel.progress.update(luck_one=250, luck_two=279)
    assert visit(ctx, Options(True, True)) == NOW + timedelta(minutes=30)
    snapshot = ctx.ledger.daily
    assert snapshot.valid(NOW) and not snapshot.valid(ctx.midnight)
    assert panel.log.count("row") == 2 and panel.log.count("tiers") == 1
    assert snapshot.rows["luck_one"].claimed and snapshot.rows["luck_two"].current == 279
    assert snapshot.rows["essence"].dungeon == "Fire"
    assert snapshot.rows["story"].current == 6 and all(snapshot.rewards.values())
    assert panel.scene == "island" and ctx.ledger.pending is None


@pytest.mark.parametrize("width", [1280, 1558, 1680])
def test_paid_once_per_gap_and_exact_round_limit(width):
    ctx = context(width)
    visit(ctx, Options(True, True, True, True))
    assert ctx.panel.log.count("draw") == 3 and ctx.panel.log.count("pay") == 1
    assert ctx.receipt("enhance1").values["spent"] == 2000
    assert ctx.ledger.daily.points == 45 and sum(ctx.ledger.daily.rewards.values()) == 2
    assert ctx.panel.scene == "island" and not ctx.ledger.pending
    boundary = context(width)
    boundary.panel.wallet = 10000
    visit(boundary, Options(summon_unknown=True, enhance_rune=True))
    assert boundary.panel.log.count("draw") == 3 and "pay" not in boundary.panel.log


@pytest.mark.parametrize("missing", ["row", "tier", "both", "none"])
def test_recheck_uses_final_claim_state(missing):
    ctx = context()
    board = ctx.panel
    board.progress.update(board.target)
    board.claimed.update(board.target)
    board.points, board.checks = 100, 5
    if missing in {"row", "both"}:
        board.claimed.remove("login")
    if missing in {"tier", "both"}:
        board.checks -= 1
    due = visit(ctx, Options())
    assert due == (ctx.midnight if missing == "none" else NOW + timedelta(minutes=30))
    assert visit(ctx, Options(True, True)) == ctx.midnight
    assert all(ctx.ledger.daily.rewards.values()) and all(
        row.claimed for row in ctx.ledger.daily.rows.values()
    )


def test_recheck_is_configured_and_never_rolls_past_the_next_day():
    ctx = context()
    ctx.panel.catalog["recheck_minutes"] = 47
    assert visit(ctx, Options()) == NOW + timedelta(minutes=47)
    late = context(now=NOW.replace(hour=23, minute=56))
    assert visit(late, Options()) == late.midnight


def test_read_only_defaults_and_missing_summons():
    ctx = context(issue="millions")
    ctx.panel.progress["summon"] = 2
    visit(ctx, Options())
    assert "row" not in ctx.panel.log and "summon" not in ctx.panel.log
    visit(ctx, Options(summon_unknown=True))
    assert ctx.panel.log.count("draw") == 1 and ctx.receipt("summon3").values["stock"] == 6
    assert ctx.receipt("summon3").values["before"] == 122_000_000


@pytest.mark.parametrize(
    "issue", ["rune_mana", "stars", "pay", "plus_two", "misplaced", "empty", "single", "full", "draw_mana"]
)
def test_no_payment_on_missing_proof(issue):
    ctx = context(issue=issue)
    rune = issue in {"rune_mana", "stars", "pay", "plus_two", "misplaced"}
    visit(ctx, Options(enhance_rune=rune, summon_unknown=not rune))
    assert not {"draw", "pay"} & set(ctx.panel.log)
    assert ctx.panel.scene == "island" and ctx.ledger.pending is None


@pytest.mark.parametrize("issue", ["wrong_level", "guild"])
def test_partial_or_inconsistent_scan_never_published(issue):
    ctx = context(issue=issue)
    with pytest.raises(Takeover):
        visit(ctx, Options(True, True, True, True))
    assert ctx.ledger.daily is None and not {"draw", "pay", "row", "tiers"} & set(ctx.panel.log)


@pytest.mark.parametrize("issue", ["swap", "mismatch", "left", "changed", "stale", "no_progress", "no_claim"])
def test_unreconciled_input_blocks_replay(issue):
    ctx = context(issue=issue)
    rune = issue in {"swap", "mismatch", "left"}
    with pytest.raises(Takeover):
        visit(
            ctx, Options(claim_rows=True, summon_unknown=not rune and issue != "no_claim", enhance_rune=rune)
        )
    assert ctx.ledger.pending
    with pytest.raises(LedgerError):
        context(store=ctx.store)
    if issue == "changed":
        assert "draw" not in ctx.panel.log
    if issue in {"swap", "left"}:
        assert "accept_rune" not in ctx.panel.log


def test_checks_cannot_exceed_actual_score():
    panel = Board()
    panel.points, panel.checks = 45, 3
    with pytest.raises(Takeover, match="UnexpectedCheck"):
        rewards(panel)


def test_cross_midnight_drops_expired_snapshot():
    clock = iter([NOW, NOW, NOW, NOW, NOW + timedelta(days=1)])
    ctx = context(clock=lambda: next(clock))
    with pytest.raises(Takeover, match="ReinspectClock"):
        visit(ctx, Options(True, True))
    assert not ctx.ledger.pending and "row" not in ctx.panel.log


def test_five_checks_never_replace_the_ten_row_scan():
    ctx = context()
    ctx.panel.points, ctx.panel.checks = 100, 5
    ctx.panel.progress.update(luck_one=250, luck_two=500)
    ctx.panel.claimed.update({"luck_one", "luck_two"})
    visit(ctx, Options(claim_rows=True, claim_tiers=True))
    assert ctx.panel.log.count("row") == 1 and "tiers" not in ctx.panel.log
    assert ctx.ledger.daily.rows["login"].claimed


@pytest.mark.parametrize("regression", [0, 1, 2])
@pytest.mark.parametrize("allow", [True, False])
def test_same_day_completed_payment_refuses_regressed_progress(regression, allow):
    ctx = context()
    ctx.panel.progress["summon"] = 2
    visit(ctx, Options(summon_unknown=True))
    regressed = context(store=ctx.store)
    regressed.panel.progress["summon"] = regression
    with pytest.raises(Takeover, match="MissionRegressed"):
        visit(regressed, Options(summon_unknown=allow))
    assert regressed.ledger.daily is None
    assert "draw" not in regressed.panel.log


def test_tier_only_and_single_transaction_equality():
    ctx = context()
    ctx.panel.points, ctx.panel.wallet = 45, 1585
    visit(ctx, Options(claim_tiers=True, summon_unknown=True))
    assert ctx.panel.log.count("tiers") == 1
    assert not {"draw", "pay", "row"} & set(ctx.panel.log)
    assert not ctx.ledger.daily.rows["login"].claimed


def test_authorization_denies_truthy_string():
    ctx = context()
    with pytest.raises(Takeover, match="InvalidMissionPermit"):
        visit(ctx, Options(summon_unknown="false"))
    assert not ctx.panel.log


@pytest.mark.parametrize("width", [1280, 1558, 1680])
def test_panel_controls_keep_offset_inside_native_regions(width):
    panel = Board(width)
    nodes = {}
    for path in (BUNDLE / "pipeline/mission").rglob("*.json"):
        nodes.update(json.loads(path.read_bytes()))
    for signal in (
        "single",
        "ten",
        "draw_mana",
        "empty",
        "hundred",
        "book",
        "selected",
        "rune_mana",
        "pay",
        "accept",
        "launch",
        "stars",
        "power",
    ):
        x, y, w, h = panel.boxes(signal)[0]
        left, top, span, height = nodes[panel.spec.signals[signal]]["roi"]
        if left < 0:
            left += width
        assert left <= x < x + w <= left + (span or width) and top <= y < y + h <= top + height, signal
        if signal == "single":
            # Cropping the adjacent quantity suffix creates a second false single button.
            tx, ty, tw, th = panel.boxes("ten")[0]
            assert x + w < tx and tx + tw <= left + span and top <= ty < ty + th <= top + height


def test_multiple_item_names_must_not_pay():
    ctx = context(issue="duplicate_item")
    visit(ctx, Options(enhance_rune=True))
    assert not {"inspect", "pay"} & set(ctx.panel.log)
    assert "close_item" in ctx.panel.log and ctx.panel.scene == "island"


@pytest.mark.parametrize("tier", ["阿美利亚的幸运Ⅰ", "阿美利亚的幸运Ⅱ"])
def test_duplicate_claimed_luck_suffix_is_not_inferred_by_position(monkeypatch, tier):
    ctx = context()
    ctx.panel.claimed.update({"luck_one", "luck_two"})
    monkeypatch.setitem(NAMES, "luck_one", tier)
    monkeypatch.setitem(NAMES, "luck_two", tier)
    with pytest.raises(Takeover, match="AmbiguousLuck"):
        visit(ctx, Options())
    assert ctx.ledger.daily is None


@pytest.mark.parametrize("key,other", [("luck_one", "luck_two"), ("luck_two", "luck_one")])
def test_counter_does_not_override_a_conflicting_luck_suffix(monkeypatch, key, other):
    ctx = context()
    ctx.panel.progress.update(luck_one=250, luck_two=279)
    monkeypatch.setitem(NAMES, key, NAMES[other])
    with pytest.raises(Takeover, match="AmbiguousLuck"):
        visit(ctx, Options(claim_rows=True, claim_tiers=True, summon_unknown=True))
    assert ctx.ledger.daily is None and not ctx.ledger.pending
    assert not {"row", "tiers", "draw"} & set(ctx.panel.log)


def test_missing_luck_suffix_uses_distinct_counters(monkeypatch):
    ctx = context()
    ctx.panel.progress.update(luck_one=250, luck_two=279)
    for key in ("luck_one", "luck_two"):
        monkeypatch.setitem(NAMES, key, NAMES[key][:-1])
    visit(ctx, Options())
    rows = ctx.ledger.daily.rows
    assert rows["luck_one"].current == 250 and rows["luck_two"].current == 279


def test_uncapped_claim_requires_a_score_increase():
    ctx = context()
    panel = ctx.panel
    act = panel.act

    def hold_score(command, *args, **kwargs):
        result = act(command, *args, **kwargs)
        panel.points = 0
        return result

    panel.act = hold_score
    with pytest.raises(Takeover, match="UnconfirmedClaim"):
        visit(ctx, Options(claim_rows=True))
    assert ctx.ledger.pending and not ctx.receipt("login")


@pytest.mark.parametrize("suffix", [("Ⅱ", "(250/250)"), ("Ⅱ(250/250)",), ("Ⅰ", "Ⅰ", "(250/250)")])
def test_split_luck_suffix_disagrees_before_any_payment(suffix):
    ctx = context()
    ctx.panel.progress.update(luck_one=250, luck_two=279)
    items = ctx.panel.items

    def split(field):
        parts = []
        for m, box in items(field):
            if field == "names" and m["luck"] and m["target"] == "250":
                for term in (m["luck"], *suffix):
                    parts.append((ctx.panel.spec.reads[field].parse(term), box))
            else:
                parts.append((m, box))
        return parts

    ctx.panel.items = split
    with pytest.raises(Takeover, match="AmbiguousLuck"):
        visit(ctx, Options(claim_rows=True, summon_unknown=True))
    assert not {"draw", "row"} & set(ctx.panel.log)
    assert ctx.ledger.daily is None


@pytest.mark.parametrize("title", ["水之征服者", "黑暗征服者", "未知征服者"])
def test_title_cannot_contradict_the_attribute_in_the_detail(monkeypatch, title):
    monkeypatch.setitem(NAMES, "essence", title)
    ctx = context()
    with pytest.raises(Takeover, match="UnknownEssence"):
        visit(ctx, Options(summon_unknown=True))
    assert "draw" not in ctx.panel.log and ctx.ledger.daily is None


@pytest.mark.parametrize("item,prior", [("story", 9), ("summon", 2), ("enhance", 1), ("friends", 4)])
def test_persist_player_observations_but_never_plan_from_invalidated_scan(tmp_path, item, prior):
    from sw_core.state import StateStore
    from tests.test_gap import plan

    def restart(now=NOW):
        return context(store=StateStore(tmp_path, "profile"), now=now)

    initial = restart()
    initial.panel.progress[item] = prior
    visit(initial, Options())
    old = initial.ledger.daily
    assert old.rows[item].current == prior
    for _ in range(2):
        again = restart()
        again.panel.progress[item] = 0
        with pytest.raises(Takeover, match="MissionRegressed"):
            visit(again, Options(claim_rows=True, summon_unknown=True))
        assert not {"draw", "pay", "row"} & set(again.panel.log)
        current = again.store.read()
        assert current.daily is None and current.daily_floor == old
        assert plan(current, NOW, order=("story",)) is None
    repaired = restart()
    repaired.panel.progress[item] = prior
    visit(repaired, Options())
    assert repaired.ledger.daily == old and repaired.ledger.daily_floor is None
    tomorrow = restart(NOW + timedelta(days=1))
    tomorrow.panel.progress[item] = 0
    visit(tomorrow, Options())
    assert tomorrow.ledger.daily.rows[item].current == 0 and not tomorrow.ledger.daily_floor


def test_same_day_change_of_essence_rejects_even_a_matching_detail(monkeypatch):
    initial = context()
    visit(initial, Options())
    monkeypatch.setitem(NAMES, "essence", "水之征服者")
    ctx = context(store=initial.store)
    match = ctx.panel.match
    ctx.panel.match = lambda k, *a: (
        ctx.panel.spec.reads[k].parse("通关水之地下城10次(0/10)") if k == "dungeon" else match(k, *a)
    )
    with pytest.raises(Takeover, match="MissionRegressed"):
        visit(ctx, Options())
    assert not ctx.ledger.daily and ctx.ledger.daily_floor == initial.ledger.daily


def test_abbreviated_wallet_requires_one_consistent_opening_range():
    ctx = context()
    board = ctx.panel
    match = board.match
    board.match = lambda key, *a: (
        board.spec.reads[key].parse(f"{123 - board.progress['summon']}M")
        if key == "draw_wallet"
        else match(key, *a)
    )
    with pytest.raises(Takeover, match="InconsistentRoundBalance"):
        visit(ctx, Options(summon_unknown=True))
    assert ctx.ledger.pending and ctx.receipt("summon1") and not ctx.receipt("summon3")
    with pytest.raises(LedgerError):
        context(store=ctx.store)
