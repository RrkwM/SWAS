"""Exercise the real Visit/Panel wrappers on synthetic semantic frames, including the click frame."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import msgspec
import pytest
from msgspec.structs import replace

from sw_core.contracts import Evidence, LedgerError, Takeover, UnknownPage
from sw_core.foreground import Visit
from sw_core.freebies import Options, visit
from sw_core.resources import BUNDLE, Workflow
from sw_core.state import Ledger
from tests.memory import active_ticket

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


@dataclass(frozen=True)
class Token:
    data: tuple

    @property
    def lastindex(self):
        return len(self.data)

    def __getitem__(self, index):
        return str(self.data[max(index - 1, 0)])


class Screen:
    def __init__(self, owner, state):
        self.width = owner.width
        self.spec, self.kind = owner.spec, state
        self.signals, self.fields = {}, {}
        self.names = {state}
        if state == "mailbox":
            self.mark("mail_close", owner.positioned(491, 93, 46, 40))
        if state in {"friend_list", "members"}:
            self.names.add("social")
        if state in {"spent", "sold", "attended"}:
            self.names.add(dict(spent="wheel", sold="crystal_shop", attended="attendance")[state])

    def mark(self, name, *boxes):
        self.signals[self.spec.signals[name]] = list(boxes)
        return self

    def add(self, **values):
        self.fields.update(values)
        return self

    def match(self, names):
        for key in names:
            if key in {self.spec.scenes[k] for k in self.names}:
                return key, (50, 50, 60, 60)
            if hits := self.signals.get(key):
                return key, hits[0]
        return None, None

    def boxes(self, node):
        return self.signals.get(node, [])

    def value(self, field, box):
        key = next(k for k, value in self.spec.reads.items() if value is field)
        v = self.fields.get(key)
        return v(box) if callable(v) else v

    def text(self, field, box):
        value = self.value(field, box)
        if value is not None:
            return Token(value if isinstance(value, tuple) else (value,))
        return None

    def items(self, field, box):
        return [
            (Token((n,)), (180, 266 + i * 94, 41, 23)) for i, n in enumerate(self.value(field, box) or ())
        ]


class Client:
    def __init__(self, width=1280):
        self.width, self.runtime = width, self
        definition = {}
        for folder in ("", "zh_cn"):
            raw = json.loads((BUNDLE / "manifest" / folder / "freebies.json").read_bytes())
            definition.update(raw["activities"]["freebies"])
        self.spec = msgspec.convert(definition, type=Workflow)
        self.manifest = SimpleNamespace(activities={"freebies": self.spec})
        self.go, self.actions, self.plan = [], [], []
        self.current = None
        self.stale = {}
        self.record = Ledger(0, active_ticket(NOW), None, 0)

    def read(self):
        return self.record

    def save(self, value):
        assert self.record.revision == value.revision
        self.record = replace(value, revision=value.revision + 1)
        return self.record

    def start(self, now=NOW):
        ctx = Visit(self, "freebies", "DailyFreebies", self, None, now)

        def navigate(page):
            self.go.append(page)
            if not self.plan:
                self.page("world" if page == "map" else "island")

        ctx.panel.go = navigate
        return ctx

    def positioned(self, x, y, w=36, h=25):
        return self.width // 2 + x, y, w, h

    def page(self, name):
        self.current = Screen(self, name)
        return self.current

    def then(self, command, dest=None, box=None):
        step = self.spec.commands[command]
        source = self.current
        assert step.source in source.names
        if step.control not in source.signals:
            source.mark(command, box or self.positioned(0, 300))
        self.current = Screen(self, dest or step.targets[0])
        self.plan.append((step, source, self.current))
        return self.current

    def observation(self):
        return self.plan[0][1] if self.plan else self.current

    def checked(self, step, check, *, restrict):
        key = next(k for k, v in self.spec.commands.items() if v == step)
        assert self.plan and self.plan[0][0] == step, key
        _, before, after = self.plan[0]
        assert after.kind in step.targets
        if key in self.stale:
            self.stale[key](before)
        if not check(before):
            raise UnknownPage("Rejected")
        if key in {
            "friend_give",
            "wish_accept",
            "gift_send",
            "mail_gift",
            "rewards_collect",
            "rift_accept",
            "guild_claim",
        }:
            assert self.record.pending
        self.plan.pop(0)
        self.actions.append((key, restrict))
        return Evidence(step.entry, (self.spec.scenes[after.kind],), 2)

    def complete(self):
        assert not self.plan and not self.record.pending and self.current.kind in {"island", "world"}
        assert self.record.batch.ticket == "ticket"


@pytest.mark.parametrize("width", [1280, 1680])
def test_wish_rechecks_balance_and_daily_rollover(width):
    c = Client(width)
    c.page("island")
    c.then("wish_pick")
    c.then("wheel_open").add(wish_count=1, wish_wallet=230).mark("wings", c.positioned(241, 296))
    c.then("wish_ask").add(prayer_message=True)
    c.then("wish_accept", box=c.positioned(-138, 412)).add(wish_count=0, wish_wallet=230).mark(
        "wings", c.positioned(241, 296)
    ).mark("wish_ask", c.positioned(245, 395))
    c.then("wheel_close")
    ctx = c.start()
    assert visit(ctx, Options(wish=True)) == ctx.midnight
    c.complete()
    assert ctx.receipt("wish").values == {"used": 1, "balance": 230}
    visit(c.start(), Options(wish=True))
    assert c.go == ["home"]
    later = c.start(NOW + timedelta(days=1))
    visit(later, Options(wish=True))
    assert later.receipt("wish").status == "no_anchor" and len(c.go) == 2


@pytest.mark.parametrize("fault", ["paid", "zero", "ambiguous", "drift", "money", "rejected"])
def test_denied_or_unproven_wish(fault):
    c = Client()
    c.page("island")
    c.then("wish_pick")
    wheel = c.then("wheel_open").add(wish_count=int(fault != "zero"), wish_wallet=320)
    wheel.mark("wings", c.positioned(218, 300)).mark("wish_ask", c.positioned(241, 395))
    if fault != "zero":
        prayer = c.then("wish_ask").add(prayer_message=True)
        if fault == "paid":
            prayer.mark("paid", c.positioned(-50, 285))
            c.then("wish_cancel", box=c.positioned(100, 401))
        else:
            if fault == "ambiguous":
                prayer.mark("wish_accept", c.positioned(-128, 402), c.positioned(80, 402))
            if fault == "rejected":
                c.stale["wish_accept"] = lambda f: f.mark("paid", c.positioned(-30, 250))
            result = c.then("wish_accept", box=c.positioned(60 if fault == "drift" else -121, 405))
            result.add(wish_count=0, wish_wallet=310).mark("wings", c.positioned(262, 313))
            result.mark("wish_ask", c.positioned(248, 399))
    c.then("wheel_close")
    ctx = c.start()
    if fault in {"paid", "zero"}:
        visit(ctx, Options(wish=True))
        c.complete()
        assert ctx.receipt("wish").status in {"empty", "declined"}
    else:
        with pytest.raises(Takeover):
            visit(ctx, Options(wish=True))
        with pytest.raises(LedgerError):
            c.start()
        assert c.record.pending and not c.record.receipts
    assert ("wish_accept", None) in c.actions if fault == "money" else ("wish_accept", None) not in c.actions


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("case", ["claimed", "full", "paid", "changed", "unsafe", "bad_stock"])
def test_crystal_card_is_free_and_capacity_is_read(width, case):
    c = Client(width)
    c.page("world")
    plus = c.positioned(271, 198)
    c.then("rift_open").add(stock=(11 if case == "full" else 8, 12), portal_free=True).mark(
        "rift_store", plus
    )
    if case != "full":
        card = c.positioned(-410, 466)
        shop = c.then("rift_store").add(card_name=True, card_today=0, card_gain=3, rift_wallet=834)
        shop.mark("rift_offer", card)
        if case == "paid":
            shop.fields["card_today"] = 1
            c.then("shop_close")
        else:
            quote = c.then("rift_offer").add(quote_stock=(8, 12)).mark("rift_accept", c.positioned(-183, 490))
            if case == "unsafe":
                quote.mark("ask_fee", c.positioned(-125, 520))
                c.then("rift_cancel", box=c.positioned(101, 495))
                c.then("shop_close")
            else:
                c.then("rift_accept")
                c.then("purchase_ack", box=c.positioned(-18, 377)).add(
                    card_name=True,
                    card_today=1,
                    card_paid=True,
                    rift_wallet=833 if case == "changed" else 834,
                )
                c.then("shop_close").add(stock=(10 if case == "bad_stock" else 11, 12)).mark(
                    "rift_store", plus
                )
    c.then("rift_close", box=c.positioned(282, 141))
    ctx = c.start()
    if case in {"changed", "bad_stock"}:
        with pytest.raises(Takeover):
            visit(ctx, Options(rift=True))
        assert c.record.pending and not ctx.receipt("rift")
    else:
        visit(ctx, Options(rift=True))
        c.complete()
        assert c.go == ["map"]
        if case == "claimed":
            assert ctx.receipt("rift").values == {"gained": 3, "capacity": 12, "balance": 834}
        else:
            assert ("rift_accept", None) not in c.actions and ctx.receipt("rift").status != "claimed"


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("case", ["claimed", "missing", "no_funds", "wrong_row", "wrong_amount"])
def test_gift_notice_and_single_matched_mail(width, case):
    c = Client(width)
    c.page("island")
    notice = c.then("news_open")
    if case != "missing":
        notice.add(gift_notice=True)
        c.then("news_follow", box=c.positioned(295, 183)).add(move_message=True)
        c.then("move_accept", box=c.positioned(-152, 416))
        c.then("membership_close", box=c.positioned(466, 27)).add(free_tag=True)
        c.then("gift_send").add(gift_quantity=35).mark("receipt_icon", c.positioned(-32, 247))
        c.then("gift_ack", box=c.positioned(-31, 559))
        c.then("recommendations_close")
    else:
        c.then("news_close")
    inbox = c.then("mail_open")
    if case != "missing":
        inbox.mark("mail_label", c.positioned(-370, 229, 251, 48))
        inbox.mark("mail_icon", c.positioned(124, 224 if case != "wrong_row" else 320))
        inbox.mark("mail_gift", c.positioned(365, 240), c.positioned(364, 336))
        inbox.add(mail_quantity=32 if case == "wrong_amount" else 35, mail_wallet=491)
    if case in {"claimed", "no_funds"}:
        c.then("mail_gift").add(mail_wallet=526 if case == "claimed" else 491)
    c.then("mail_close")
    ctx = c.start()
    if case == "no_funds":
        with pytest.raises(Takeover):
            visit(ctx, Options(gift=True))
        assert ctx.receipt("gift").status == "mailed" and c.record.pending
        return
    visit(ctx, Options(gift=True))
    c.complete()
    assert not any(k.startswith("rewards") for k, _ in c.actions)
    if case == "claimed":
        assert ctx.receipt("gift").values == {"balance": 526, "amount": 35}
        assert ("mail_gift", c.positioned(286, 213, 216, 72)) in c.actions
    else:
        assert not any(k == "mail_gift" for k, _ in c.actions)
        assert ctx.receipt("gift").status == ("unavailable" if case == "missing" else "mailed")


@pytest.mark.parametrize("state", ["claimed", "empty", "declined", "stale", "unexpected"])
def test_only_explicit_bulk_permission_and_verify_empty(state):
    c = Client(1680)
    c.page("island")

    def controls(view):
        view.mark("energy_only", c.positioned(125, 145)).mark("rewards_preview", c.positioned(325, 145))

    controls(c.then("mail_open"))
    if state == "empty":
        c.then("rewards_preview", "no_mail")
    else:
        summary = c.then("rewards_preview", "summary")
        summary.mark("bulk_check", c.positioned(-346, 192), c.positioned(-210, 192), c.positioned(180, 442))
        summary.mark("rewards_cancel", c.positioned(92, 581))
        if state == "declined":
            summary.mark("unsafe_mail", c.positioned(45, 235))
            c.then("rewards_cancel", box=c.positioned(92, 581))
        else:
            if state == "stale":
                c.stale["rewards_collect"] = lambda f: f.add(preview_risk=[1])
            controls(c.then("rewards_collect", box=c.positioned(-135, 581)))
            c.then("rewards_preview", "summary" if state == "unexpected" else "no_mail")
    if state not in {"declined", "unexpected"}:
        c.then("rewards_ack", box=c.positioned(-26, 391))
    if state != "unexpected":
        c.then("mail_close")
    ctx = c.start()
    if state in {"stale", "unexpected"}:
        with pytest.raises(Takeover):
            visit(ctx, Options(rewards=True))
        assert c.record.pending and not ctx.receipt("rewards")
        return
    visit(ctx, Options(rewards=True))
    c.complete()
    assert ctx.receipt("rewards").status == state
    assert (
        ("rewards_collect", None) in c.actions
        if state == "claimed"
        else ("rewards_collect", None) not in c.actions
    )


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("state", ["claimed", "empty", "no_badge", "disabled", "mismatch"])
def test_guild_requires_badge_and_verified_completion(width, state):
    c = Client(width)
    c.page("island")
    c.then("social_open", "friend_list")
    members = c.then("guild_tab")
    members.mark("attendance_open", (134, 621, 63, 31))
    if state == "empty":
        members.mark("checked", (41, 629, 48, 43))
    elif state != "no_badge":
        members.mark("badge", (220, 602, 18, 19))
        attendance = c.then("attendance_open").add(guild_energy=10, guild_points=10)
        if state == "disabled":
            attendance.mark("dim", c.positioned(-95, 580, 190, 71))
        else:
            c.then("guild_claim", box=c.positioned(-95, 580, 190, 71))
            c.then("guild_ack", box=c.positioned(-14, 517)).mark("dim", c.positioned(-95, 580, 190, 71))
        after = c.then("attendance_close", box=c.positioned(396, 36))
        if state == "claimed":
            after.mark("checked", (41, 629, 48, 43))
    c.then("social_close")
    ctx = c.start()
    if state == "mismatch":
        with pytest.raises(Takeover):
            visit(ctx, Options(guild=True))
        assert c.record.pending and not ctx.receipt("guild")
        return
    visit(ctx, Options(guild=True))
    c.complete()
    if state == "claimed":
        assert ctx.receipt("guild").values == {"energy": 10, "points": 10}
    else:
        assert ("guild_claim", None) not in c.actions
        assert ctx.receipt("guild").status == ("empty" if state == "empty" else "unverified")


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("state", ["claimed", "wrong_row", "same_page", "balance", "missing", "lost_overlap"])
def test_friends_same_row_balance_and_progress(width, state):
    c = Client(width)
    x = 956 + round(0.76 * (width - 1280))
    top, bottom = (x, 274, 47, 23), (x, 565, 47, 23)
    c.page("island")
    c.then("social_open", "members")
    first = c.then("friends_tab")
    before = [1024, 3567, 4789, 5011]
    first.mark("friend_give", top).mark("friend_scroll", bottom)
    first.add(friend_label=[1], friend_wallet=None if state == "missing" else 430, friend_rows=before)
    if state != "missing":
        second = c.then("friend_give").add(friend_label=[1], friend_rows=before)
        second.add(friend_wallet=430 if state == "balance" else 450)
        second.mark("friend_scroll", bottom, top if state != "wrong_row" else (x, 369, 47, 23))
        if state in {"claimed", "same_page", "lost_overlap"}:
            last = c.then("friend_scroll")
            after = before if state == "same_page" else [4789, 5011, 6331, 8808]
            if state == "lost_overlap":
                after = [8131, 8257, 8356]
            last.add(friend_label=[1], friend_wallet=450, friend_rows=after)
            last.mark("friend_give", bottom)
            if state == "claimed":
                c.then("friend_give").add(friend_label=[1], friend_wallet=470).mark("friend_scroll", bottom)
    c.then("social_close")
    ctx = c.start()
    if state in {"balance", "wrong_row"}:
        with pytest.raises(Takeover):
            visit(ctx, Options(friends=True, friend_limit=2))
        assert c.record.pending and not ctx.receipt("friends")
        return
    visit(ctx, Options(friends=True, friend_limit=2))
    c.complete()
    gives = [rect for cmd, rect in c.actions if cmd == "friend_give"]
    assert gives == ([] if state == "missing" else [top, bottom] if state == "claimed" else [top])
    assert ctx.receipt("friends").values["sent"] == len(gives)
    assert sum(k == "friend_scroll" for k, _ in c.actions) == int(state != "missing")


@pytest.mark.parametrize(
    "bad", [Options(gift=1), Options(friends=True, friend_limit=True), Options(friends=True, friend_limit=0)]
)
def test_invalid_options_are_rejected_before_navigation(bad):
    c = Client()
    with pytest.raises(Takeover):
        visit(c.start(), bad)
    assert not c.actions and not c.go


def test_default_off_independence_and_reset():
    c = Client()
    c.page("island")
    ctx = c.start()
    assert visit(ctx, Options()) == ctx.midnight
    assert not c.go and not c.actions and not ctx.ledger.receipts
    c.page("world")
    visit(ctx, Options(wish=True, rift=True))
    assert set(ctx.ledger.receipts[ctx.task]) == {"wish", "rift"}
    assert c.go == ["home", "map"]
    assert not c.actions


@pytest.mark.parametrize("labels", [[], [1, 1]])
def test_heart_needs_exactly_one_matching_label(labels):
    c = Client()
    c.page("island")
    rows = c.then("social_open", "friend_list")
    rows.mark("friend_give", (956, 274, 47, 23)).add(friend_label=labels, friend_wallet=430)
    c.then("social_close")
    ctx = c.start()
    visit(ctx, Options(friends=True))
    assert ctx.receipt("friends").values == {"sent": 0}
    c.complete()


def test_outstanding_gift_never_reuses_shop_or_bulk_claim():
    c = Client()
    ctx = c.start()
    ctx.note("gift", "mailed", amount=25)
    c.page("island")
    inbox = c.then("mail_open")
    inbox.mark("mail_label", c.positioned(-370, 229, 251, 48))
    inbox.mark("mail_icon", c.positioned(124, 224))
    inbox.mark("mail_gift", c.positioned(365, 240))
    inbox.add(mail_quantity=30, mail_wallet=491)
    c.then("mail_close")
    visit(ctx, Options(gift=True, rewards=True))
    c.complete()
    assert ctx.receipt("gift").status == "mailed"
    assert ctx.receipt("rewards").status == "outstanding_gift"
    assert c.actions == [("mail_open", None), ("mail_close", None)]


@pytest.mark.parametrize(
    "text, risky",
    [
        ("能量+30", True),
        ("体力", True),
        ("白翅膀", True),
        ("次元能量", True),
        ("次能", True),
        ("支付水晶", True),
        ("魔力石", False),
        ("神秘召唤书", False),
    ],
)
def test_mail_risk_parser(text, risky):
    assert bool(Client().spec.reads["preview_risk"].parse(text)) is risky


def test_rewards_alone_do_not_claim_a_recognized_special_gift():
    c = Client()
    c.page("island")
    inbox = c.then("mail_open")
    inbox.mark("rewards_preview", c.positioned(146, 126)).mark("mail_label", c.positioned(-370, 229))
    c.then("mail_close")
    ctx = c.start()
    visit(ctx, Options(rewards=True))
    c.complete()
    assert ctx.receipt("rewards").status == "unavailable" and ctx.receipt("gift") is None


def test_no_extra_heart_if_restarted_before_social_close():
    c = Client()
    ctx = c.start()
    ctx.note("friends", "progress", sent=3, balance=671)
    visit(c.start(), Options(friends=True, friend_limit=3))
    assert c.record.receipts[ctx.task]["friends"].status == "claimed"
    assert not c.go and not c.actions


@pytest.mark.parametrize("issue", ["no_cancel", "risk", "unchecked", "outside", "energy_missing", "overlap"])
def test_mail_requires_separation_selection_and_no_risk(issue):
    c = Client(1280)
    c.page("island")
    mailbox = c.then("mail_open")
    mailbox.mark("rewards_preview", c.positioned(325, 145))
    if issue != "energy_missing":
        mailbox.mark("energy_only", c.positioned(309 if issue == "overlap" else 125, 145))
    if issue not in ("energy_missing", "overlap"):
        summary = c.then("rewards_preview", "summary")
        if issue != "unchecked":
            summary.mark("bulk_check", c.positioned(-496 if issue == "outside" else -346, 192))
        if issue == "risk":
            summary.add(preview_risk=[1])
        if issue == "no_cancel":
            ctx = c.start()
            with pytest.raises(Takeover, match="MissingPreviewCancel"):
                visit(ctx, Options(rewards=True))
            assert not ctx.ledger.pending and not any(k == "rewards_collect" for k, _ in c.actions)
            return
        c.then("rewards_cancel", box=c.positioned(92, 581))
    c.then("mail_close")
    ctx = c.start()
    visit(ctx, Options(rewards=True))
    c.complete()
    assert not any(cmd == "rewards_collect" for cmd, _ in c.actions)
    assert ctx.receipt("rewards").status in ("unavailable", "declined")
