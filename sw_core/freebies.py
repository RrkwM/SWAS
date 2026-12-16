"""Independent daily grants, each bound to its own observed control and receipt."""

from dataclasses import dataclass
from datetime import datetime

from sw_core.contracts import Fault, Takeover
from sw_core.foreground import Visit
from sw_core.vision import verify_shared_cross


@dataclass(frozen=True)
class Options:
    wish: bool = False
    gift: bool = False
    rift: bool = False
    friends: bool = False
    guild: bool = False
    rewards: bool = False
    friend_limit: int = 5


def _one(view, signal):
    hits = view.boxes(signal)
    return hits[0] if len(hits) == 1 else None


def _number(view, key, box=None):
    token = view.match(key, box)
    if token:
        return int(token[1] if token.lastindex else token[0])
    return None


def _inside(box, area):
    x, y, w, h = box
    left, top, width, height = area
    return left <= x < x + w <= left + width and top <= y < y + h <= top + height


def _act(panel, command, check=None, restrict=None):
    def permit(view):
        if view.kind == "mailbox":
            cross = _one(view, "mail_close")
            x, y, w, h = panel.catalog["bounds"]["mail_close"]
            if not cross or not _inside(cross, (view.width // 2 + x, y, w, h)):
                return False
            verify_shared_cross(cross, view.boxes("news_close"), "UnexpectedMailOverlay")
        hits = [b for b in view.boxes(command) if not restrict or _inside(b, restrict)]
        if len(hits) != 1:
            return False
        if command in panel.catalog["bounds"]:
            x, y, w, h = panel.catalog["bounds"][command]
            if not _inside(hits[0], (view.width // 2 + x, y, w, h)):
                return False
        return check is None or bool(check(view))

    return panel.act(command, permit, restrict=restrict)


def _finish(ctx, key, status="claimed", **values):
    ctx.finish(
        may_credit_energy=key in ("wish", "guild"), receipts=ctx.record(key, status, ctx.midnight, **values)
    )


def _today(ctx, key):
    receipt = ctx.receipt(key)
    return receipt if receipt and receipt.day == ctx.day else None


def _wish(ctx):
    p = ctx.panel
    if not _one(p.view("island"), "wish_pick"):
        return ctx.note("wish", "no_anchor")
    _act(p, "wish_pick")
    _act(p, "wheel_open")
    wheel = p.view("wheel")
    balance = _number(wheel, "wish_wallet")
    count = _number(wheel, "wish_count")

    def free(view):
        return (
            view.has("wings") and _number(view, "wish_count") == 1 and _number(view, "wish_wallet") == balance
        )

    def prayer(view):
        return view.match("prayer_message") and not view.has("paid")

    if balance is None or not free(wheel):
        _act(p, "wheel_close")
        return ctx.note("wish", "empty" if count == 0 else "unverified")
    _act(p, "wish_ask", free)
    if not prayer(p.view("prayer")):
        _act(p, "wish_cancel")
        _act(p, "wheel_close")
        return ctx.note("wish", "declined")
    ctx.begin("wish")
    _act(p, "wish_accept", prayer)
    result = p.view("spent")
    if (
        not result.has("wings")
        or _number(result, "wish_count") != 0
        or _number(result, "wish_wallet") != balance
    ):
        raise Takeover("UnverifiedWish")
    _finish(ctx, "wish", used=1, balance=balance)
    _act(p, "wheel_close")


def _stock(view, field="stock"):
    if token := view.match(field):
        have, capacity = int(token[1]), int(token[2])
        if 0 <= have <= capacity:
            return have, capacity
    return None


def _rift(ctx):
    p = ctx.panel
    gain = p.catalog["crystal_gain"]
    if not _one(p.view("world"), "rift_open"):
        return ctx.note("rift", "no_anchor")
    _act(p, "rift_open")
    panel = p.view("crack")
    before = _stock(panel)
    if not before or before[1] - before[0] < gain or not panel.match("portal_free"):
        _act(p, "rift_close")
        return ctx.note("rift", "full" if before and before[1] - before[0] < gain else "unavailable")
    _act(p, "rift_store", lambda v: _stock(v) == before and v.match("portal_free"))
    store = p.view("crystal_shop")
    box = _one(store, "rift_offer")
    balance = _number(store, "rift_wallet")

    def card(view, claimed):
        return (
            view.match("card_name", box)
            and _number(view, "card_today", box) == int(claimed)
            and _number(view, "rift_wallet") == balance
            and (view.match("card_paid", box) if claimed else _number(view, "card_gain", box) == gain)
        )

    def quote(view):
        return view.has("rift_accept") and not view.has("ask_fee") and _stock(view, "quote_stock") == before

    if not box or balance is None or store.has("sent") or not card(store, False):
        _act(p, "shop_close")
        _act(p, "rift_close")
        return ctx.note("rift", "unavailable")
    _act(p, "rift_offer", lambda v: _one(v, "rift_offer") == box and card(v, False) and not v.has("sent"))
    if not quote(p.view("crystal_quote")):
        _act(p, "rift_cancel")
        _act(p, "shop_close")
        _act(p, "rift_close")
        return ctx.note("rift", "declined")
    ctx.begin("rift")
    _act(p, "rift_accept", quote)
    _act(p, "purchase_ack")
    if not card(p.view("sold"), True):
        raise Takeover("RiftOfferUnverified")
    _act(p, "shop_close", lambda v: card(v, True))
    if _stock(p.view("crack")) != (before[0] + gain, before[1]):
        raise Takeover("RiftStockUnverified")
    _finish(ctx, "rift", gained=gain, capacity=before[1], balance=balance)
    _act(p, "rift_close")


def _dispatch(ctx):
    p = ctx.panel
    _act(p, "news_open")
    news = p.view("notices")
    if not _one(news, "news_follow") or not news.match("gift_notice"):
        _act(p, "news_close")
        return None
    _act(p, "news_follow", lambda v: v.match("gift_notice"))

    def move(view):
        return view.match("move_message") and not view.has("paid")

    if not move(p.view("move")):
        _act(p, "move_cancel")
        _act(p, "news_close")
        return None
    if _act(p, "move_accept", move) == "membership":
        _act(p, "membership_close")
    shop = p.view("recommendations")
    if not _one(shop, "gift_send") or not shop.match("free_tag"):
        _act(p, "recommendations_close")
        return None
    ctx.begin("dispatch")
    _act(p, "gift_send", lambda v: v.match("free_tag"))
    receipt = p.view("dispatched")
    amount = _number(receipt, "gift_quantity")
    if not _one(receipt, "receipt_icon") or not amount:
        raise Takeover("UnknownDispatch")
    _finish(ctx, "gift", "mailed", amount=amount)
    _act(p, "gift_ack")
    _act(p, "recommendations_close")
    return amount


def _gift_row(view):
    label = _one(view, "mail_label")
    if not label:
        return None
    x, y = label[:2]
    icons = [b for b in view.boxes("mail_icon") if 427 < b[0] - x < 574 and -29 < b[1] - y < 20]
    area = x + 656, y - 16, 216, 72
    if len(icons) != 1 or not _inside(area, (0, 0, view.width, 720)):
        return None
    amount = _number(view, "mail_quantity", icons[0])
    balance = _number(view, "mail_wallet")
    if amount and balance is not None and sum(_inside(b, area) for b in view.boxes("mail_gift")) == 1:
        return area, amount, balance
    return None


def _gift(ctx):
    p = ctx.panel
    old = _today(ctx, "gift")
    dispatch = old.values["amount"] if old and old.status == "mailed" else _dispatch(ctx)
    _act(p, "mail_open")
    row = _gift_row(p.view("mailbox"))
    if not row or dispatch and row[1] != dispatch:
        _act(p, "mail_close")
        if not dispatch:
            ctx.note("gift", "unavailable")
        return
    area, amount, balance = row
    ctx.begin("gift")
    _act(p, "mail_gift", lambda v: _gift_row(v) == row, area)
    updated = p.view("mailbox")
    if updated.has("mail_label") or _number(updated, "mail_wallet") != balance + amount:
        raise Takeover("GiftNotCredited")
    _finish(ctx, "gift", amount=amount, balance=balance + amount)
    _act(p, "mail_close")


def _bulk_controls(view):
    energy, bulk = _one(view, "energy_only"), _one(view, "rewards_preview")
    return (
        energy
        and bulk
        and not view.has("mail_label")
        and 125 < bulk[0] - energy[0] < 281
        and abs(energy[1] - bulk[1]) < 16
        and energy[0] + energy[2] < bulk[0]
    )


def _bulk_safe(view):
    # Accept the game's own selection, never modify the filter or tap items.
    x, y, w, h = view.spec.catalog["preview_grid"]
    grid = (view.width // 2 + x, y, w, h)
    return (
        any(_inside(box, grid) for box in view.boxes("bulk_check"))
        and _one(view, "rewards_cancel") is not None
        and not view.has("unsafe_mail")
        and not view.items("preview_risk")
    )


def _rewards(ctx):
    p = ctx.panel
    _act(p, "mail_open")
    inbox = p.view("mailbox")
    if not _bulk_controls(inbox):
        _act(p, "mail_close")
        return ctx.note("rewards", "unavailable")

    if _act(p, "rewards_preview", _bulk_controls) == "no_mail":
        ctx.note("rewards", "empty")
    elif not _bulk_safe(summary := p.view("summary")):
        if not _one(summary, "rewards_cancel"):
            raise Takeover("MissingPreviewCancel")
        _act(p, "rewards_cancel")
        _act(p, "mail_close")
        return ctx.note("rewards", "declined")
    else:
        ctx.begin("rewards")
        _act(p, "rewards_collect", _bulk_safe)
        if _act(p, "rewards_preview", _bulk_controls) != "no_mail":
            raise Takeover("UnverifiedInbox")
        _finish(ctx, "rewards")
    _act(p, "rewards_ack")
    _act(p, "mail_close")


def _social(p, tab, scene):
    target = _act(p, "social_open")
    if target != scene and _one(p.view("social"), tab):
        target = _act(p, tab)
    return target == scene


def _guild(ctx):
    p = ctx.panel
    if not _social(p, "guild_tab", "members"):
        _act(p, "social_close")
        return ctx.note("guild", "unavailable")

    def ready(view):
        badge, sign = _one(view, "badge"), _one(view, "attendance_open")
        return (
            badge
            and sign
            and not view.has("checked")
            and 41 <= badge[0] - sign[0] <= sign[2] + 83
            and -33 <= badge[1] - sign[1] <= 19
        )

    panel = p.view("members")
    if not ready(panel):
        completed = panel.has("checked") and not panel.has("badge")
        _act(p, "social_close")
        return ctx.note("guild", "empty" if completed else "unverified")
    _act(p, "attendance_open", ready)
    rewards = p.view("attendance")
    energy = _number(rewards, "guild_energy")
    points = _number(rewards, "guild_points")

    def valid(view):
        return (
            not view.has("dim")
            and view.has("guild_claim")
            and _number(view, "guild_energy") == energy
            and _number(view, "guild_points") == points
        )

    if not energy or not points or not valid(rewards):
        _act(p, "attendance_close")
        _act(p, "social_close")
        return ctx.note("guild", "unverified")
    ctx.begin("guild")
    _act(p, "guild_claim", valid)
    _act(p, "guild_ack")
    _act(p, "attendance_close", lambda v: v.has("dim") and not v.has("guild_claim"))
    after = p.view("members")
    if not after.has("checked") or after.has("badge"):
        raise Takeover("AttendanceUnverified")
    _finish(ctx, "guild", energy=energy, points=points)
    _act(p, "social_close")


def _row_state(view, box, active):
    bright = view.boxes("friend_give")
    dark = view.boxes("friend_scroll")
    left, top = box[:2]

    def near(b):
        return abs(b[0] - left) <= 7 and abs(b[1] - top) <= 7

    yes, no = (bright, dark) if active else (dark, bright)
    return sum(map(near, yes)) == 1 and not any(map(near, no)) and len(view.items("friend_label", box)) == 1


def _send(ctx, view, box, sent):
    p = ctx.panel
    balance = _number(view, "friend_wallet")
    if balance is None:
        return None

    def valid(fresh):
        return _number(fresh, "friend_wallet") == balance and _row_state(fresh, box, True)

    ctx.begin("friends")
    _act(p, "friend_give", valid, box)
    after = p.view("friend_list")
    total = balance + p.catalog["friend_gain"]
    if _number(after, "friend_wallet") != total or not _row_state(after, box, False):
        raise Takeover("HeartNotVerified")
    _finish(ctx, "friends", "progress", sent=sent + 1, balance=total)
    return after


def _rows(view):
    return tuple(token[0] for token, _ in sorted(view.items("friend_rows"), key=lambda item: item[1][1]))


def _friends(ctx, limit):
    p = ctx.panel
    old = _today(ctx, "friends")
    sent = old.values.get("sent", 0) if old else 0
    if not _social(p, "friends_tab", "friend_list"):
        _act(p, "social_close")
        return ctx.note("friends", "unavailable", sent=sent)
    seen, last = set(), ()
    view = p.view("friend_list")
    for page in range(p.catalog["friend_scrolls"] + 1):
        rows = _rows(view)
        if page and (rows in seen or not any(last[-i:] == rows[:i] for i in range(1, len(last)))):
            break
        seen.add(rows)
        last = rows
        for _ in range(limit - sent):
            buttons = sorted(view.boxes("friend_give"), key=lambda b: b[1])
            box = next((b for b in buttons if _row_state(view, b, True)), None)
            if not box or not (after := _send(ctx, view, box, sent)):
                break
            sent += 1
            view = after
        if sent >= limit or len(rows) < 2 or page == p.catalog["friend_scrolls"]:
            break
        dark = [b for b in view.boxes("friend_scroll") if b[1] > 474 and _row_state(view, b, False)]
        if not dark or view.boxes("friend_give"):
            break
        box = max(dark, key=lambda b: b[1])
        _act(p, "friend_scroll", lambda v: _row_state(v, box, False) and _rows(v) == rows, box)
        view = p.view("friend_list")
    _act(p, "social_close")
    previous = _today(ctx, "friends")
    values = previous.values if previous else {}
    ctx.note("friends", "claimed" if sent == limit else "limited", ctx.midnight, **{**values, "sent": sent})


def visit(ctx: Visit, options: Options) -> datetime:
    checks = {
        "wish": _wish,
        "gift": _gift,
        "friends": lambda c: _friends(c, options.friend_limit),
        "guild": _guild,
        "rewards": _rewards,
        "rift": _rift,
    }
    if any(type(getattr(options, key)) is not bool for key in checks):
        raise Takeover("InvalidGrant")
    if options.friends and (type(options.friend_limit) is not int or not 1 <= options.friend_limit <= 50):
        raise Takeover("InvalidFriendLimit")
    for key, run in checks.items():
        if not getattr(options, key):
            continue
        previous = _today(ctx, key)
        if previous and previous.status not in {"mailed", "progress"}:
            continue
        if key == "friends" and previous and previous.values.get("sent", 0) >= options.friend_limit:
            ctx.note(key, "claimed", ctx.midnight, **previous.values)
            continue
        if key == "rewards" and (gift := _today(ctx, "gift")) and gift.status == "mailed":
            ctx.note(key, "outstanding_gift")
            continue
        if key == "rift":
            ctx.panel.go("map")
        else:
            ctx.panel.go("home")
        try:
            run(ctx)
        except Takeover:
            raise
        except Fault as exc:
            if ctx.ledger.pending:
                raise Takeover("GrantInterrupted") from exc
            raise
    return ctx.midnight
