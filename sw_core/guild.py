"""Read the two independent guild PvE windows. No route from a human or unverified opponent."""

from datetime import datetime, timedelta

from sw_core.contracts import Takeover
from sw_core.foreground import Visit
from sw_core.guild_map import center, centered, locate, unique
from sw_core.guild_pve import Duel, NpcOptions, SubjugationOptions, Window
from sw_core.vision import verify_shared_cross


def _safe(view):
    if view.has("danger"):
        raise Takeover("ForbiddenGuildPage")


def _read(view, key, box=None):
    if not view.spec.reads[key].calibrated:
        raise Takeover("UncalibratedGuildField")
    return view.match(key, box)


def _entry(view, *, slime=False):
    if not view.has("island"):
        return False
    _safe(view)
    island = unique(view, "island")
    x, y = center(island)
    if not 85 < x < view.width - 85 or not _read(view, "entry", island):
        return False
    if not slime:
        return True
    if not view.has("slime"):
        return False
    u, v = center(unique(view, "slime"))
    left, top, right, bottom = view.spec.catalog["slime_offset"]
    return left < x - u < right and top < y - v < bottom


def _card(view):
    _safe(view)
    # Three independently identified columns. Only the orange badge is an input.
    for key in ("npc", "second", "third", "badge"):
        centered(view, key)
    if not view.has("live"):
        return False
    centered(view, "live")
    return True


def _read_swords(view, catalog):
    _safe(view)
    swords = sorted(center(b) for b in view.boxes("sword"))
    total = catalog["swords"]
    # Only lit icons were observed. Absent matches cannot prove consumed tickets.
    if len(swords) != total:
        return None
    row, tolerance_x, tolerance_y = catalog["sword_row"]
    for i, (x, y) in enumerate(swords):
        expected = view.width // 2 + (i - total // 2) * catalog["spacing"]
        if abs(x - expected) > tolerance_x or abs(y - row) > tolerance_y:
            raise Takeover("MisplacedGuildSword")
    return total


def _outposts(view):
    out = {}
    for box in view.boxes("outpost"):
        match = _read(view, "opponent", box)
        if not match or int(match[0]) in out:
            raise Takeover("AmbiguousGuildOpponent")
        out[int(match[0])] = box
    if not out:
        raise Takeover("MissingGuildOpponent")
    return out


def _preview(view):
    _safe(view)
    centered(view, "first_round")
    centered(view, "second_round")
    centered(view, "attack")
    cross = centered(view, "preview_x")
    verify_shared_cross(cross, view.boxes("news_close"), "UnexpectedGuildOverlay")
    return True


def _inspect(panel, view, target, count):
    box = _outposts(view)[target]
    x, y, w, h = box

    def same_opponent(fresh):
        return _read_swords(fresh, panel.catalog) == count and _outposts(fresh).get(target) == box

    panel.act("inspect", same_opponent, restrict=(x - 6, y - 6, w + 12, h + 12))
    panel.act("dismiss", _preview)
    if _read_swords(panel.view("board"), panel.catalog) != count:
        raise Takeover("ChangedGuildSwords")


def _window(ctx, view, count):
    reading = _read(view, "window")
    if not reading:
        raise Takeover("UnknownGuildWindow")
    hours, minutes, seconds = map(int, reading.groups())
    duration = timedelta(hours=hours, minutes=minutes, seconds=seconds)
    if not timedelta() < duration <= timedelta(days=1):
        raise Takeover("InvalidGuildClock")
    opponents = tuple(sorted(_outposts(view)))
    return Window(ctx.day, ctx.instant() + duration, count, opponents)


def _back(view):
    _safe(view)
    x, y = center(unique(view, "back"))
    near, top, far, bottom = view.spec.catalog["return_edge"]
    return near < view.width - x < far and top < y < bottom


def _retry(ctx):
    return min(ctx.midnight, ctx.instant() + timedelta(minutes=ctx.panel.catalog["recheck_minutes"]))


def npc(ctx: Visit, options: NpcOptions) -> datetime:
    panel = ctx.panel
    catalog = panel.catalog
    order = options.validate(catalog)
    if not locate(panel, ("east", "west"), _entry):
        return _retry(ctx)
    panel.act("locate", _entry)
    if not _card(panel.view("choice")):
        panel.act("back", lambda v: len(v.boxes("dismiss_key")) == 1 and not _card(v))
        due = _retry(ctx)
        ctx.note("window", "unavailable", due)
        return due
    panel.act("opponents", _card)
    view = panel.view("board")
    count = _read_swords(view, catalog)
    if count is None:
        panel.act("leave", _back)
        ctx.note("window", "uncalibrated", ctx.midnight)
        return ctx.midnight
    window = _window(ctx, view, count)
    last = ctx.receipt("attempts")
    used = last.values.get("spent") if last and last.day == ctx.day else 0
    spent = window.spent(catalog)
    if type(used) is not int or not 0 <= used <= spent:
        raise Takeover("IncreasedGuildSwords")
    status = "observed"
    details = dict(spent=spent, left=count, ends=int(window.due.timestamp()))
    if order and options.mode != "window":
        target = order[0]
        if target not in window.opponents:
            status = "unavailable"
        elif options.mode == "preview":
            _inspect(panel, view, target, count)
            status = "preview"
            details["target"] = target
        else:
            if Duel(window, target).permitted(options, catalog, ctx.instant(), used=used):
                # No post-attack evidence exists in this pack. Never expose a generic fight control.
                raise Takeover("MissingNpcBattleEvidence")
            status = "uncalibrated" if spent < options.daily_limit else "limited"
    panel.act("leave", lambda v: _back(v) and _read_swords(v, catalog) == count)
    ctx.note("attempts", status, ctx.midnight, **details)
    return ctx.midnight


def _opens(view, now, catalog):
    _safe(view)
    if now.utcoffset() is None:
        raise Takeover("MissingTimezone")
    reading = _read(view, "begins")
    if not reading or not view.has("disabled"):
        raise Takeover("UnknownSubjugationPeriod")
    try:
        due = datetime(*map(int, reading.groups()), tzinfo=now.tzinfo)
    except ValueError as exc:
        raise Takeover("InvalidSubjugationDate") from exc
    if not now < due <= now + timedelta(days=catalog["interval_days"]):
        raise Takeover("InvalidSubjugationDate")
    return due


def subjugation(ctx: Visit, options: SubjugationOptions) -> datetime:
    panel = ctx.panel
    if options.permitted(panel.catalog):
        raise Takeover("MissingSubjugationBattleEvidence")
    previous = ctx.receipt("opening")
    if previous and previous.status == "closed" and previous.due > ctx.instant().timestamp():
        return datetime.fromtimestamp(previous.due, ctx.instant().tzinfo)

    def arrived(view):
        return _entry(view, slime=True)

    if not locate(panel, ("east", "west"), arrived):
        return _retry(ctx)
    panel.act("check", arrived)

    def prompt(view):
        _safe(view)
        centered(view, "yes")
        return True

    panel.act("enter", prompt)
    due = _opens(panel.view("closed"), ctx.instant(), panel.catalog)
    panel.act("exit", lambda v: _back(v) and _opens(v, ctx.instant(), panel.catalog) == due)
    ctx.note("opening", "closed", due)
    return due
