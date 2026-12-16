"""P2 checkpoints independent of the local OCR model and original screenshots."""

from datetime import datetime, timezone
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from sw_core.commission import Commission
from sw_core.contracts import Policy, Screen, Takeover, UnknownPage
from sw_core.planning import Plan
from sw_core.refill import RefillUI, invoice
from sw_core.resources import BUNDLE
from sw_core.state import StateStore
from sw_core.vision import Reader
from tests.memory import device_for, scene


def board(name, width=1280):
    layout = {
        "full": [("rb_full", 361, 237), ("rb_yes", 437, 394)],
        "bag": [("rb_wallet", 955, 341)],
        "summary": [
            ("rb_header", 99, 80),
            ("rb_result", 323, 216),
            ("rb_again", 623, 600),
            ("rb_exit", 1171, 77),
        ],
        "region": [
            ("rb_header", 99, 80),
            ("rb_region", 320, 373),
            ("btn_energy_plus", 755, 147),
            ("rb_cairos", 976, 345),
        ],
        "entering": [("rb_list", 524, 47)],
        "floors": [("rb_list", 524, 47), ("rb_fight", 1029, 611)],
        "retain": [
            ("rb_pending", 422, 257),
            ("rb_exit", 1171, 77),
            ("rb_keep_yes", 496, 406),
            ("rb_keep_no", 664, 394),
        ],
        "warning": [("rb_warning", 334, 211), ("rb_quality_yes", 437, 438)],
        "blocked": [("rb_team", 140, 199), ("rb_start", 1048, 545), ("rb_checked", 991, 431)],
        "store": [("rb_store", 1076, 87), ("rb_crystal", 540, 517)],
        "mail": [("rb_mail_energy", 765, 224), ("rb_mail_energy", 765, 320), ("btn_close_x", 1131, 93)],
        "other": [("gift_mail", 765, 224), ("rb_mail_energy", 765, 320), ("btn_close_x", 1131, 93)],
    }
    image = np.zeros((720, width, 3), dtype=np.uint8)
    for key, x, y in layout[name]:
        [path] = (BUNDLE / "image").rglob(key + ".png")
        item = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        x += (width - 1280) // 2
        h, w = item.shape[:2]
        image[y : y + h, x : x + w] = item
    return image


def guarded_action(dev, width):
    driver = dev.driver
    driver.frames.clear()
    driver.frames.append(board("full", width))
    port = dev.farm_port
    source = port.peek()
    assert source.kind == "full"
    step = dev.manifest.battle.commands["open_bag"]
    with pytest.raises(Takeover, match="MissingInputPermit"):
        dev.run(step.entry, {dev.manifest.battle.scenes["bag"]})

    def hit(x, y):
        driver.inputs.append((x, y))
        driver.frames.clear()
        driver.frames.append(board("bag", width))
        return True

    driver.click = hit
    dev.runtime.checked(step, lambda obs: Reader(dev.manifest.battle, obs).read() == source)
    [(x, y)] = driver.inputs
    assert 437 <= x - (width - 1280) // 2 < 616 and 394 <= y < 474
    driver.inputs.clear()


@pytest.mark.parametrize("width", [1280, 1680])
def test_fresh_guards_and_centered_control(width):
    dev = device_for()
    guarded_action(dev, width)
    for key, kind in (("warning", "quality"), ("blocked", "unsafe")):
        dev.driver.frames.clear()
        dev.driver.frames.append(board(key, width))
        assert dev.farm_port.peek().kind == kind


def test_refuse_changed_frame_at_input():
    dev = device_for(board("full"))
    step = dev.manifest.battle.commands["open_bag"]
    with pytest.raises((Takeover, UnknownPage)):
        dev.runtime.checked(step, lambda frame: False)
    assert not dev.driver.inputs
    with pytest.raises(Takeover, match="MissingInputPermit"):
        dev.run(step.entry, {dev.manifest.battle.scenes["bag"]})


def test_unowned_inventory_precedes_intent(tmp_path):
    dev = device_for(board("full"))
    store = StateStore(tmp_path, "offline")
    visit = Commission(dev.farm_port, store, Policy(20, True, True, 1000, True, True, True), {})
    with pytest.raises(Takeover, match="UnownedInterception"):
        visit.visit(Plan("Primary", "Giant", "lucky"), datetime.now(timezone.utc))
    assert not store.path.exists() and not dev.driver.inputs


@pytest.fixture(scope="module")
def spec():
    return device_for().manifest.battle


@pytest.mark.parametrize("suffix", ["IⅣ", "IV", "IIV", "1V", "Ⅳ"])
def test_tier_only_in_energy_card(spec, suffix):
    field = spec.reads["product"]
    assert field.parse("补充能量 " + suffix)[1] == "IV"
    assert field.parse("次元洞口能量" + suffix) is None
    assert field.parse("竞技场出战券" + suffix) is None
    assert field.parse("补充能量III")[1] == "III"
    assert spec.reads["gain"].parse("300")[1] == spec.reads["gain"].parse("+300")[1]
    assert not spec.reads["cost"].parse("1 50")


@pytest.mark.parametrize(
    "line,valid",
    [
        ("使用150水晶购买补充能量IⅣ（+500能量）×1吗？", True),
        ("使用150水晶购买补充能量IV（+500能量）吗？", True),
        ("使用150水晶购买补充能量III（+500能量）吗？", False),
        ("使用150友情点购买补充能量IV（+500能量）吗？", False),
        ("使用150水晶购买补充能量IV（+500能量）×2吗？", False),
        ("使用1 50水晶购买补充能量IV（+500能量）吗？", False),
        ("使用150水晶购买500次元能量吗？", False),
    ],
)
def test_invoice_not_interchangeable(spec, line, valid):
    reader = SimpleNamespace(match=lambda key: spec.reads[key].parse(line))
    offer = Screen("refill_offer", dict(currency="Crystal", tier="IV", cost=150, gain=500, quantity=1))
    if valid:
        assert invoice(reader, offer) == Screen("refill_confirm", offer.fields)
    else:
        with pytest.raises(Takeover):
            invoice(reader, offer)


def test_reject_preselected_friend_amount(spec):
    offer = Screen("refill_offer", dict(currency="Friend", tier="", cost=500, gain=20, quantity=1))
    for line in (
        "使用500友情点兑换20能量吗？",
        "使用500友情点兑换20能量×5吗？",
        "使用500友情点兑换20能量×1吗？",
    ):
        reader = SimpleNamespace(match=lambda key: spec.reads[key].parse(line))
        if "×1" in line:
            assert invoice(reader, offer).kind == "refill_confirm"
        else:
            with pytest.raises(Takeover):
                invoice(reader, offer)


def test_refill_ui_revalidates_card_and_selected_balance(spec):
    texts = {
        "balance_crystal": "200",
        "balance_friend": "600",
        "shop_energy": "50/120",
        "crystal_quantity": "×1",
        "available": "剩余2次",
        "invoice": "使用150水晶购买补充能量IV（+500能量）吗？",
    }
    reader = SimpleNamespace(
        match=lambda key, box=None: spec.reads[key].parse(texts[key]),
        offers=lambda **_: {
            "IV": dict(
                product="energy", tier="IV", currency="Crystal", cost=150, gain=500, rect=(530, 510, 20, 26)
            )
        },
    )
    ui = RefillUI(SimpleNamespace(_step=None))
    ui.origin = Screen("ready", dict(energy=50, capacity=120))
    ui.before = dict(energy=50, capacity=120, Crystal=200)
    offer, rect = ui._shop(reader, "Crystal", "IV")
    offer.require(remaining=2, balance=200, quantity=1)
    assert rect == (530, 510, 20, 26)
    texts["balance_crystal"] = "201"
    with pytest.raises(Takeover, match="ChangedBalance"):
        ui._shop(reader, "Crystal", "IV")


def test_invoice_rejects_split_tokens(spec):
    from sw_core.maa import Recognition

    words = [
        SimpleNamespace(text=token, box=[i, 0, 5, 10])
        for i, token in enumerate(["使用1", "50水晶购买补充能量IV（+500能量）×1吗？"])
    ]
    result = SimpleNamespace(hit=True, filtered_results=words, all_results=words)
    frame = Recognition(board("store"), lambda *args: result)
    assert frame.text(spec.reads["invoice"], None) is None


def test_visit_does_not_reuse_previous_preparation(tmp_path):
    dev = device_for(board("full"))
    port = dev.farm_port
    port.preparation = {"energy": 900}
    port.scope = "result"
    visit = Commission(
        port, StateStore(tmp_path, "offline"), Policy(20, False, False, 0, False, False, False), {}
    )
    with pytest.raises(Takeover, match="UnownedInterception"):
        visit.visit(Plan("Primary", "Giant", "lucky"), datetime.now(timezone.utc))
    assert port.scope is None and port.preparation is None


@pytest.mark.parametrize("width", [1280, 1680])
def test_battle_marks_and_stage_center(width):
    image = np.zeros((720, width, 3), np.uint8)
    dev = device_for(image)
    spec = dev.manifest.battle
    for key, asset, x, y in [
        ("Mark", "rb_mark", 832, 278),
        ("Stamp", "rb_sold", 848, 295),
        ("Arrow", "rb_arrow", 488, 240),
    ]:
        [path] = (BUNDLE / "image").rglob(asset + ".png")
        item = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        x += (width - 1280) // 2
        h, w = item.shape[:2]
        image.fill(0)
        image[y : y + h, x : x + w] = item
        detected = dev.runtime.observation().match([spec.signals[key]])[1]
        assert detected and abs(detected[0] - x) <= 1 and abs(detected[1] - y) <= 1


@pytest.mark.parametrize("scope", ["bag", "result"])
@pytest.mark.parametrize("warning", [True, False])
def test_native_sale_needs_input_admission(scope, warning):
    dev = device_for()
    port = dev.farm_port
    port.scope = scope
    quote = Screen(scope + "_quote", dict(scope=scope, count=2, mana=300))
    port.source = Screen("quality", dict(scope=scope)) if warning else quote
    port.quality_quote = quote if warning else None
    with pytest.raises(Takeover, match="MissingInputPermit"):
        port.act("accept_quality" if warning else "confirm_sale", port.source)
    assert not dev.driver.inputs


@pytest.mark.parametrize("scope", ["bag", "result"])
def test_quality_without_direct_quote_is_never_accepted(scope):
    dev = device_for(board("warning"))
    port = dev.farm_port
    port.source = Screen("quality", {})
    port.scope = scope
    with pytest.raises(Takeover, match="MissingSaleQuote"):
        port.act("accept_quality", Screen("quality", dict(scope=scope)))
    assert not dev.driver.inputs


@pytest.mark.parametrize(
    "outcome", ["stall_after_change", "moving", "unverified", "wrong_stage", "broken", "missing_rows"]
)
def test_list_requires_two_successful_stable_swipes(outcome):
    port = device_for().farm_port
    panel = Screen("panel", dict(energy=600, pool="normal", capacity=500))
    stage = Screen(
        "floors",
        dict(region="Cairos", target="Giant", cleared=True, fight=True, price=9, floor="bottom", rows="a|b"),
    )
    events = []

    def step(command, source):
        events.append(command)
        if command == "browse":
            return stage
        if command == "probe_bottom":
            if outcome == "broken":
                raise Takeover("InputUnconfirmed")
            changes = {
                "stall_after_change": {"rows": "b|c"},
                "moving": {"rows": str(len(events))},
                "wrong_stage": {"target": "other"},
                "unverified": {"cleared": False},
                "missing_rows": {"rows": ""},
            }
            return Screen("floors", stage.fields | changes[outcome])
        assert command == "fight"
        return Screen("ready", {})

    port._step = step
    if outcome == "stall_after_change":
        assert port.act("prepare", panel, target="Giant").kind == "ready"
        assert events == ["browse"] + ["probe_bottom"] * 3 + ["fight"]
    else:
        with pytest.raises(Takeover):
            port.act("prepare", panel, target="Giant")
        assert "fight" not in events and events.count("probe_bottom") <= port.spec.max_scrolls


@pytest.mark.parametrize("width", [1280, 1680])
def test_payment_requires_unique_centered_button(spec, width):
    box = (width // 2 - 130, 416, 44, 29)
    extra = (width - 128, 419, 50, 24)
    frame = SimpleNamespace(width=width, boxes=lambda _: [box])
    reader = Reader(spec, frame)
    assert reader.centered_control("Pay") == box
    for buttons in ([], [extra], [box, extra], [box, box]):
        frame.boxes = lambda _: buttons
        with pytest.raises(Takeover):
            reader.centered_control("Pay")


def test_switch_discards_ephemeral_ui_context():
    dev = device_for(board("full"))
    port = dev.farm_port
    port.quality_quote = Screen("bag_quote", {})
    port.preparation = {"price": 9}
    dev.on_task_switch()
    assert port.quality_quote is None and port.preparation is None


def test_limit_is_not_a_remaining_count(spec):
    for name in ("available", "friend_available"):
        assert not spec.reads[name].parse("限购1次")
        assert spec.reads[name].parse("剩余0次")[1] == "0"


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("command,sign", [("scroll_back", 1), ("scroll_right", -1)])
def test_horizontal_swipe_is_relative_to_currency(width, command, sign):
    dev = device_for(board("store", width))
    port = dev.farm_port
    store = port.read()
    observed = []

    def swipe(x, y, x2, y2, duration):
        observed.append((x, y, x2, y2))
        return duration > 0

    dev.driver.swipe = swipe
    assert port._step(command, store).kind == "store"
    [(x, y, x2, y2)] = observed
    delta = (width - 1280) // 2
    assert 540 <= x - delta <= 562 and 517 <= y <= 545
    assert 540 <= x2 - delta - sign * 340 <= 562 and 517 <= y2 <= 545


@pytest.mark.parametrize("value", ["×2", "数量5", "×0", "×?", "×1 0"])
def test_reject_visible_unexpected_pack_size(spec, value):
    texts = {
        "balance_crystal": "200",
        "shop_energy": "50/120",
        "crystal_quantity": value,
        "option_quantity": value,
        "available": "",
        "option_limit": "",
    }
    reader = SimpleNamespace(
        match=lambda key, box=None: spec.reads[key].parse(texts[key]),
        offers=lambda **_: {
            "IV": dict(
                product="energy", tier="IV", currency="Crystal", cost=150, gain=500, rect=(530, 510, 20, 26)
            )
        },
    )
    with pytest.raises(Takeover):
        RefillUI(SimpleNamespace(_step=None))._shop(reader, "Crystal", "IV")


@pytest.mark.parametrize("width", [1280, 1680])
def test_small_luck_digits_do_not_capture_the_animated_margin(spec, width):
    from sw_core.maa import Recognition

    regions = []

    def recognize(kind, params, image):
        assert kind == "OCR" and params.only_rec and params.threshold >= 0.8
        regions.append(params.roi)

    reader = Reader(spec, Recognition(board("mail", width), recognize))
    icon = (width // 2 - 124, 146, 34, 28)
    reader.match("luck", icon)
    [(x, y, w, h)] = regions
    assert icon[0] <= x and x + w <= icon[0] + icon[2]
    assert w >= 32 and y == icon[1] + icon[3] and 18 <= h <= 24


@pytest.mark.parametrize("width", [1280, 1680])
def test_mail_balance_excludes_luck_and_amount_follows_icon(spec, width):
    from sw_core.maa import Recognition

    regions = []

    def recognize(kind, params, image):
        assert kind == "OCR" and params.only_rec
        regions.append(params.roi)

    offset = (width - 1280) // 2
    reader = Reader(spec, Recognition(board("mail", width), recognize))
    reader.match("mail_energy")
    reader.match("mail_gain", (765 + offset, 224, 42, 42))
    (x, y, w, h), (u, v, a, b) = regions
    assert width - 170 <= x <= width - 138 and width - 26 <= x + w <= width
    assert y <= 22 < 41 <= y + h < 56
    assert 733 + offset <= u <= 763 + offset and 808 + offset <= u + a < 836 + offset
    assert 266 <= v <= 268 < 291 <= v + b < 310


@pytest.mark.parametrize("width", [1280, 1680])
def test_mail_binds_first_row_and_rejects_neighboring_evidence(width):
    dev = device_for(board("mail", width))
    spec = dev.manifest.battle
    ui = dev.farm_port.refill
    ui.origin = Screen("ready", dict(energy=3939, capacity=500))
    shift = (width - 1280) // 2
    icon = (765 + shift, 224, 42, 42)
    claim = (1008 + shift, 234, 62, 39)
    shared = (1138 + shift, 94, 39, 42)
    texts = {"mail_energy": "3,939/500", "mail_gain": "+50", "mail_empty": ""}
    controls = {spec.signals["Claim"]: [claim], spec.signals["InboxSharedX"]: [shared]}

    def text(rule, anchor):
        key = next(k for k in texts if rule == spec.reads[k])
        if key == "mail_gain":
            assert tuple(anchor) == icon
        return rule.parse(texts[key])

    def read():
        native = dev.runtime.observation()
        frame = SimpleNamespace(
            width=width,
            text=text,
            boxes=lambda name: controls[name] if name in controls else native.boxes(name),
            match=lambda names: (names[0], (1, 1, 1, 1)),
        )
        return ui._mail(Reader(spec, frame))

    read().require(currency="Mail", product="energy", energy=3939, gain=50, cost=0, quantity=1)
    for signal, boxes in [
        ("Claim", []),
        ("Claim", [claim, claim]),
        ("Claim", [(claim[0], 330, 62, 39)]),
        ("Claim", [(claim[0], 269, 62, 16)]),
        ("InboxSharedX", [(948 + shift, 94, 39, 42)]),
        ("InboxSharedX", [shared, shared]),
    ]:
        name = spec.signals[signal]
        original, controls[name] = controls[name], boxes
        with pytest.raises(Takeover):
            read()
        controls[name] = original
    for key, bad in [
        ("mail_energy", "500 3,939/500"),
        ("mail_energy", "5003939/500"),
        ("mail_energy", "3,939/501"),
        ("mail_gain", "50"),
        ("mail_gain", "+5 0"),
        ("mail_gain", "+0"),
        ("mail_empty", "没有礼物"),
    ]:
        original, texts[key] = texts[key], bad
        with pytest.raises(Takeover):
            read()
        texts[key] = original
    # A crystal reward above an energy reward must never borrow the lower row's icon.
    dev.driver.frames.clear()
    dev.driver.frames.append(board("other", width))
    with pytest.raises(Takeover):
        read()
    assert not dev.driver.inputs


def test_mail_uses_public_exit_before_inbox():
    from tests.memory import scene

    dev = device_for(
        scene("Gate"),
        scene("Gate"),
        scene("Destinations"),
        scene("Destinations"),
        scene("Island"),
        scene("Island"),
    )
    port = dev.farm_port
    source = Screen("ready", dict(energy=2, capacity=100))
    port.source = source

    def step(action, page, **kw):
        if action == "leave_ready":
            return Screen("idle", {})
        assert action == "visit_mail"
        assert len(dev.driver.inputs) == 2 and kw["verify"](Reader(port.spec, dev.runtime.observation()))
        raise Takeover("MailReached")

    port.refill.step = step
    with pytest.raises(Takeover, match="MailReached"):
        port.refill.perform("find_refill", source, channel="Mail", tier="")


def test_invoice_rechecks_visible_water_and_currency(spec):
    offer = Screen(
        "refill_offer",
        dict(currency="Crystal", tier="IV", cost=150, gain=500, quantity=1, balance=300, energy=89),
    )
    texts = {
        "invoice": "使用150水晶购买补充能量IV（+500能量）吗？",
        "balance_crystal": "300",
        "shop_energy": "90/120",
    }
    reader = SimpleNamespace(match=lambda key: spec.reads[key].parse(texts[key]))
    ui = RefillUI(SimpleNamespace(_step=None))
    ui.origin = Screen("ready", dict(energy=89, capacity=120))
    ui._invoice(reader, offer).require(energy=90, balance=300)
    texts["balance_crystal"] = "301"
    with pytest.raises(Takeover):
        ui._invoice(reader, offer)
    texts.update(balance_crystal="300", shop_energy="91/120")
    with pytest.raises(Takeover):
        ui._invoice(reader, offer)


def test_refill_same_visit_survives_idle_navigation(monkeypatch, spec):
    from sw_core.navigation import NavService

    port = device_for().farm_port
    ready = Screen("ready", dict(energy=12, capacity=100))
    port.source = ready
    ui = port.refill
    events = []
    texts = {
        "invoice": "使用150水晶购买补充能量IV（+500能量）吗？",
        "balance_crystal": "300",
        "shop_energy": "12/100",
    }
    reader = SimpleNamespace(
        match=lambda key, box=None: spec.reads[key].parse(texts.get(key, "")),
        offers=lambda **_: {
            "IV": dict(
                product="energy", currency="Crystal", tier="IV", gain=500, cost=150, rect=(530, 510, 20, 26)
            )
        },
        centered_control=lambda key: (528, 407, 70, 31),
    )
    outputs = dict(
        leave_ready=Screen("idle", {}),
        reopen=Screen("panel", dict(pool="normal", energy=12, capacity=100)),
        open_shop=Screen("store", {}),
        quote_crystal=Screen("invoice", {}),
    )

    def step(command, source, **kw):
        events.append(command)
        assert source == port.source
        if "verify" in kw:
            assert kw["verify"](reader)
        port.source = outputs[command]
        return port.source

    port._step = ui.step = step
    port.peek = lambda: Screen("idle", {})
    port._observe = lambda _: Screen("gate", {})
    port.runtime.observation = lambda: None
    ui.reader = lambda: reader
    monkeypatch.setattr(NavService, "go", lambda _, target: events.append(target))
    offer = port.act("find_refill", ready, channel="Crystal", tier="IV")
    assert port.act("quote_refill", offer).kind == "refill_confirm" and port.refill is ui
    assert events == ["leave_ready", "portal", "reopen", "open_shop", "quote_crystal"]


@pytest.mark.parametrize("changed", [None, "floor", "pool", "size", "target", "transition"])
def test_victory_animation_resamples_once_before_accounting(monkeypatch, changed):
    port = device_for().farm_port
    base = dict(floor="last", pool="normal", target="Giant", size=10, luck=455)
    first = Screen("running", dict(base, done=5, transition=True))
    fresh = Screen("running", dict(base, done=6) | ({changed: True} if changed else {}))
    observations = iter([first, fresh])
    monkeypatch.setattr(port, "peek", lambda: next(observations))
    waits = []

    def wait(entry, targets):
        assert entry == port.spec.waits["round_transition"].entry
        waits.append(entry)
        return SimpleNamespace(terminal=port.spec.scenes["running"])

    monkeypatch.setattr(port.runtime, "run", wait)
    if changed:
        with pytest.raises(Takeover, match="UnstableRoundTransition"):
            port.read()
        assert port.source is None
    else:
        assert port.read() == port.source == fresh
    assert len(waits) == 1 and not port.device.driver.inputs


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("variant", ["confirm", "direct", "stale", "missing", "other", "duplicate"])
def test_native_keep_is_a_one_use_continuation(width, variant):
    from sw_core.vision import Reader

    dx = (width - 1280) // 2
    gate = scene("Gate", width=width)
    dialog = board("retain", width)
    if variant == "missing":
        dialog[394:474, dx + 664 : dx + 842] = 0
    elif variant == "other":
        dialog[406:463, dx + 155 : dx + 215] = dialog[406:463, dx + 496 : dx + 556]
        dialog[406:463, dx + 496 : dx + 556] = 0
    elif variant == "duplicate":
        dialog[406:463, dx + 155 : dx + 215] = dialog[406:463, dx + 496 : dx + 556]
    dev = device_for(board("summary", width))
    driver, spec = dev.driver, dev.manifest.battle
    cmd = spec.commands["close_result"]
    with pytest.raises(Takeover, match="InvalidEntry"):
        dev.run(cmd.confirmation.input, {spec.scenes["idle"]})
    with pytest.raises(Takeover, match="MissingConfirmationPermit"):
        dev.runtime.checked(cmd, lambda _: True)
    seen = []

    def hit(x, y):
        driver.inputs.append((x - dx, y))
        driver.frames.clear()
        driver.frames.append(dialog if len(driver.inputs) == 1 and variant != "direct" else gate)
        return True

    def permit(frame):
        seen.append((dev.runtime.bridge.frames, len(driver.inputs)))
        reader = Reader(spec, frame)
        if len(driver.inputs):
            return reader.verify_retention() and variant != "stale"
        return bool(reader.centered_control("Exit"))

    driver.click = hit
    if variant in {"confirm", "direct"}:
        proof = dev.runtime.checked(cmd, permit, confirm=permit)
        assert proof.terminal == spec.scenes["idle"]
        assert (cmd.confirmation.input in proof.nodes) == (variant == "confirm")
    else:
        with pytest.raises(Takeover, match="PipelineStopped"):
            dev.runtime.checked(cmd, permit, confirm=permit)
    assert seen[0][1] == 0
    if variant not in {"direct", "missing"}:
        assert len(seen) == 2 and seen[1][1] == 1 and seen[1][0] > seen[0][0]
    assert driver.inputs == [(1195, 102)] + ([(526, 434)] if variant == "confirm" else [])
    assert dev.runtime.guard.check is None
    # An orphaned prompt (even after a successful job) never has a second permit.
    driver.frames.clear()
    driver.frames.append(board("retain", width))
    with pytest.raises(Takeover, match="PipelineStopped"):
        dev.run(dev.manifest.entry_for("observe"), set(dev.manifest.pages.values()))
    assert len(driver.inputs) == (2 if variant == "confirm" else 1)


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("moved", [True, False])
def test_misplaced_or_duplicate_result_cross_denies_even_the_first_click(width, moved):
    from sw_core.vision import Reader

    dx = (width - 1280) // 2
    image = board("summary", width)
    image[77:127, dx + 568 : dx + 616] = image[77:127, dx + 1171 : dx + 1219]
    if moved:
        image[77:127, dx + 1171 : dx + 1219] = 0
    dev = device_for(image)
    spec = dev.manifest.battle
    close = spec.commands["close_result"]
    with pytest.raises((Takeover, UnknownPage)):
        dev.runtime.checked(
            close,
            lambda frame: bool(Reader(spec, frame).centered_control("Exit")),
            confirm=lambda _: pytest.fail("unexpected second input"),
        )
    assert not dev.driver.inputs and dev.runtime.guard.check is None


@pytest.mark.parametrize("width", [1280, 1680])
def test_delayed_floor_buttons_require_passive_wait_not_a_second_entry(width):
    dev = device_for(board("region", width))
    driver = dev.driver
    spec = dev.manifest.battle
    browse = spec.commands["browse"]
    early = board("entering", width)
    stable = board("floors", width)

    def enter(x, y):
        driver.inputs.append((x - (width - 1280) // 2, y))
        driver.frames.clear()
        # Title is already visible while the last-row control is still sliding in.
        driver.frames.extend([early] * 13 + [stable])
        return True

    driver.click = enter
    proof = dev.runtime.checked(browse, lambda _: True)
    assert proof.terminal == spec.scenes["floors"]
    assert len(driver.inputs) == 1 and driver.count >= 15
    x, y = driver.inputs[0]
    assert 976 <= x < 1192 and 345 <= y < 389
