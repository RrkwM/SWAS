"""A visible workshop visit. Only the two audited weekly recipes can be ordered."""

from dataclasses import dataclass

from msgspec.structs import replace

from sw_core.contracts import Fault, Takeover
from sw_core.cycles import ManaTrail, Order, mana_bounds, mana_debit, order_allowed, order_updates
from sw_core.exchange_plan import Options, center, close_home, number, one, plan, receivable, recheck
from sw_core.foreground import Visit

# Only these material-only recipes have audited selection and detail views.
RECIPES = frozenset({"Reappraisal", "AncientReappraisal"})


@dataclass(frozen=True)
class Recipe:
    item: str
    left: int
    quota: int
    stock: int
    cost: int
    low: int
    high: int
    ingredients: tuple[tuple[str, int, int], ...]
    button: tuple[int, ...]

    @property
    def sufficient(self):
        return self.left > 0 and all(owned >= need for _, owned, need in self.ingredients)

    def values(self):
        result = dict(
            left=self.left,
            quota=self.quota,
            stock=self.stock,
            cost=self.cost,
            balance=self.low,
            upper=self.high,
            pack=1,
        )
        for material, owned, need in self.ingredients:
            result[material] = owned
            result[material + "_cost"] = need
        return result


def _ground(view, building):
    dx, dy, size = view.spec.catalog["ground"]
    x, y = center(building)
    left, top = x + dx - size // 2, y + dy - size // 2
    area = replace(view.spec.surfaces["grass"], regions=[(left - view.width // 2, top, size, size)])
    if view.frame.covers(area):
        return left, top, size, size


def _open(panel):
    panel.go("home")
    island = panel.view("island")
    lab = one(island, "lab")
    if not lab or not _ground(island, lab):
        return False
    panel.act("select", lambda v: one(v, "lab") == lab and bool(_ground(v, lab)), restrict=lab)
    panel.act("open", lambda v: one(v, "lab") == lab and bool(one(v, "magic")))
    return True


def _close(panel):
    if panel.act("close", lambda v: bool(one(v, "exit"))) == "building":
        # Closing the panel can leave the building selected. Never tap a generic island coordinate.
        view = panel.view("building")
        lab = one(view, "lab")
        ground = lab and _ground(view, lab)
        if not ground:
            raise Takeover("NoSafeGround")
        panel.act(
            "unselect",
            lambda v: one(v, "lab") == lab and _ground(v, lab) == ground,
            restrict=ground,
        )
    close_home(panel)


def _materials(view, keys):
    catalog = view.spec.catalog
    known = {key for recipe in catalog["items"].values() for key in recipe["materials"]}
    if len(set(keys)) != len(keys) or any(view.has(k) for k in known.difference(keys)):
        return None
    rows = sorted(view.items("ingredients"), key=lambda row: row[1][0])
    if len(rows) != len(keys):
        return None
    geometry = catalog["materials"]
    result = []
    start = view.width // 2 + catalog["button"][0] - (len(keys) - 1) * geometry["stride"] // 2
    for index, (key, (label, bounds)) in enumerate(zip(keys, rows, strict=True)):
        icon = one(view, key)
        if not icon or not (amount := view.match("material", icon)):
            return None
        x, y = center(icon)
        u, v = center(bounds)
        if (
            abs(x - u) > geometry["tolerance"]
            or abs(v - y - geometry["label"]) > geometry["tolerance"]
            or abs(y - geometry["row"]) > geometry["tolerance"]
            or abs(x - start - index * geometry["stride"]) > geometry["tolerance"]
            or amount.groups() != label.groups()
        ):
            return None
        result.append((key, int(amount[1]), int(amount[2])))
    return tuple(result)


def _recipe(view, item):
    cat = view.spec.catalog
    if item not in RECIPES:
        return None
    spec = cat["items"][item]
    title = view.match("title")
    product = one(view, spec["output"])
    if (
        spec["calibrated"] is not True
        or spec["currency"] != cat["budget"]
        or not title
        or title[1] != cat["titles"][spec["key"]]
        or not product
        or any(view.has(o["output"]) for k, o in cat["items"].items() if k != item)
    ):
        return None
    button, coin, wallet = (one(view, k) for k in ("produce", "mana", "wallet"))
    if not (button and coin and wallet):
        return None
    for signal, box in (("button", button), ("wallet", wallet), ("product", product)):
        x, y = center(box)
        if abs(x - view.width // 2 - cat[signal][0]) > 5 or abs(y - cat[signal][1]) > 5:
            return None
    x, y = center(button)
    u, v = center(coin)
    if abs(u - x - cat["fee"][0]) > 16 or abs(v - y - cat["fee"][1]) > 5:
        return None
    fields = [view.match(k) for k in ("pack", "amount", "balance", "cost", "stock", "limit")]
    if not all(fields):
        return None
    pack, units, wallet, price, stock, quota = fields
    left, total = int(title[2]), int(quota[1])
    if int(pack[1]) != 1 or int(units[1]) != 1 or not 0 <= left <= total:
        return None
    ingredients = _materials(view, spec["materials"])
    if not ingredients:
        return None
    low, high = mana_bounds(number(wallet[1]), wallet[2])
    return Recipe(item, left, total, int(stock[1]), number(price[0]), low, high, ingredients, button)


def _rows(view):
    anchor = one(view, "selected")
    if not anchor:
        return ()
    cfg = view.spec.catalog["list"]
    dx, expected_y = cfg["anchor"]
    x, y = center(anchor)
    if abs(x - view.width // 2 - dx) > 5 or abs(y - expected_y) > 5:
        return ()
    return tuple(sorted((m[0], center(box)[1]) for m, box in view.items("rows")))


def _advanced(before, after, cfg):
    movement = [v - y for a, y in before for b, v in after if a == b]
    return (
        len(movement) >= 2
        and min(movement) >= cfg["minMove"]
        and max(movement) <= cfg["maxMove"]
        and max(movement) - min(movement) <= cfg["jitter"]
    )


def _entry(view, key):
    cfg = view.spec.catalog["list"]
    box = one(view, key)
    if not box:
        return None
    x, y = center(box)
    label = view.spec.catalog["titles"][key]
    rows = [v for name, v in _rows(view) if name == label]
    if (
        abs(x - view.width // 2 - cfg["column"]) <= 5
        and cfg["top"] <= y <= cfg["bottom"]
        and len(rows) == 1
        and abs(rows[0] - y) <= 5
    ):
        return box


def _select(panel, item):
    spec = panel.catalog["items"][item]
    key = spec["key"]
    cfg = panel.catalog["list"]
    view = panel.view("detail", "recipes")
    for turn in range(cfg["turns"] + 1):
        if view.has(spec["output"]):
            return _recipe(view, item)
        if view.has(key):
            box = _entry(view, key)
            if not box:
                return None
            panel.act(key, lambda v: _entry(v, key) == box, restrict=box)
            return _recipe(panel.view("detail"), item)
        # The workshop may reopen on a scrolled list. Only move toward the
        # two reviewed rows, and stop on the first lost or stationary overlap.
        labels = _rows(view)
        if len(labels) < 2 or turn == cfg["turns"]:
            return None
        panel.act("earlier", lambda v: not v.has(key) and _rows(v) == labels)
        view = panel.view("recipes")
        if not _advanced(labels, _rows(view), cfg):
            return None


def _verify(before, after):
    expected = tuple((name, owned - need, need) for name, owned, need in before.ingredients)
    if (
        not after
        or before.item != after.item
        or before.quota != after.quota
        or after.left != before.left - 1
        or after.stock != before.stock + 1
        or after.ingredients != expected
        or before.cost != after.cost
        or before.button != after.button
        or not mana_debit((before.low, before.high), (after.low, after.high), before.cost)
    ):
        raise Takeover("UnverifiedCraft")


def _make(ctx, window, quote, order, trail):
    panel = ctx.panel
    if not receivable(panel, order.item):
        raise Takeover("UncalibratedOrder")
    trail.before(quote.low, quote.high)
    ctx.begin_order(order.item)
    try:
        panel.act(
            "make",
            lambda v: (
                _recipe(v, order.item) == quote
                and receivable(panel, order.item)
                and order_allowed(ctx, window, order)
            ),
            restrict=quote.button,
        )
        panel.wait("result")
        after = _recipe(panel.view("detail"), order.item)
        _verify(quote, after)
        trail.debit(after.low, after.high, quote.cost)
        ctx.finish(
            receipts=ctx.record(order.item, "crafted", window.due, **after.values()),
            **order_updates(ctx, window, order),
        )
    except Takeover:
        raise
    except Fault as exc:
        raise Takeover("CraftInterrupted") from exc
    return after


def visit(ctx: Visit, options: Options):
    window, selected = plan(ctx, options)
    panel = ctx.panel
    if set(selected) - RECIPES or panel.catalog["budget"] != "mana":
        raise Takeover("InvalidRecipe")
    if not selected:
        return window.due
    if not _open(panel):
        return recheck(ctx, window, "workshop", "unseen")
    due = window.due
    if not panel.view("desk").has("selected"):
        panel.act("special", lambda v: bool(one(v, "special")) and not v.has("selected"))
    trail = ManaTrail()
    for item, limit in selected.items():
        quote = _select(panel, item)
        if not quote:
            due = recheck(ctx, window, item, "unverified")
            break
        if not options.spend or not receivable(panel, item):
            ctx.note(item, "quoted", window.due, **quote.values())
            continue
        if not quote.left:
            ctx.note(item, "exhausted", window.due, **quote.values())
            continue
        for _ in range(min(limit, quote.left)):
            order = Order(
                item,
                panel.catalog["budget"],
                1,
                quote.cost,
                quote.low,
                options.limits[item],
                options.budgets.get(panel.catalog["budget"]),
            )
            if order.budget is None or not quote.sufficient or not order_allowed(ctx, window, order):
                ctx.note(item, "insufficient", window.due, **quote.values())
                break
            quote = _make(ctx, window, quote, order, trail)
        else:
            continue
        break
    _close(panel)
    return due
