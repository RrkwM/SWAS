"""Model-free controls and negative cases for the two refill shop layouts."""

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from sw_core.contracts import Screen, Takeover
from sw_core.refill import RefillUI, friend_card, friend_quote
from sw_core.resources import BUNDLE
from sw_core.vision import Reader
from tests.memory import device_for


@pytest.fixture(scope="module")
def spec():
    return device_for().manifest.battle


@pytest.mark.parametrize("width", [1280, 1680])
def test_popup_controls_follow_panel(width):
    image = np.zeros((720, width, 3), np.uint8)
    shift = (width - 1280) // 2
    expected = {}
    for key, name, x, y in [
        ("ShopEnergy", "common/rb_shop_energy", 384, 577),
        ("FriendWallet", "common/rb_friend_wallet", 597, 581),
        ("CrystalWallet", "common/rb_crystal_wallet", 1027, 580),
        ("FriendHeart", "common/rb_friend_heart", 165, 485),
        ("FriendPrice", "common/rb_friend_price", 478, 411),
        ("DeclineCrystal", "zh_cn/rb_decline_crystal", 663, 410),
        ("StoreX", "common/btn_close_x", 1214, 55),
    ]:
        patch = cv2.imdecode(np.frombuffer((BUNDLE / "image" / (name + ".png")).read_bytes(), np.uint8), 1)
        h, w = patch.shape[:2]
        x += shift
        image[y : y + h, x : x + w] = patch
        expected[key] = (x, y, w, h)
    dev = device_for(image)
    reader = dev.farm_port.refill.reader()
    for key, box in expected.items():
        assert reader.centered_control(key) == box
    assert not dev.driver.inputs


def shop(spec, width, texts):
    shift = (width - 1280) // 2
    boxes = {
        "FriendItem": (165, 174, 104, 32),
        "FriendHeart": (165, 485, 36, 32),
        "FriendPrice": (478, 411, 42, 36),
        "FriendBuy": (489, 493, 73, 41),
        "FriendClose": (718, 490, 72, 44),
        "ShopTitle": (605, 50, 71, 37),
        "ShopEnergy": (384, 577, 34, 39),
        "CrystalWallet": (1027, 580, 32, 35),
        "Pay": (505, 415, 49, 50),
        "DeclineCrystal": (663, 410, 169, 58),
        "FriendWallet": (597, 581, 37, 32),
    }
    native = {spec.signals[k]: [(x + shift, y, w, h)] for k, (x, y, w, h) in boxes.items()}
    reader = Reader(spec, SimpleNamespace(width=width, boxes=lambda name: native.get(name, [])))
    reader.match = lambda k, box=None: spec.reads[k].parse(texts.get(k, ""))
    return reader, native


@pytest.mark.parametrize("width", [1280, 1680])
@pytest.mark.parametrize("cost,gain", [(2000, 80), (1500, 60), (1000, 40), (500, 40), (1000, 20), (500, 20)])
def test_friend_slider_is_not_a_payment_invoice(spec, width, cost, gain):
    texts = dict(
        friend_gain="+20",
        friend_cost="500",
        friend_total=f"确定以{cost}购买吗？",
        friend_credit=f"+{gain}",
        popup_energy="12/150",
        balance_friend="1,500",
    )
    reader, native = shop(spec, width, texts)
    ui = RefillUI(SimpleNamespace(_step=None))
    with pytest.raises(Takeover, match="MissingPurchaseLimit"):
        ui._shop(reader, "Friend", "")
    if (cost, gain) == (500, 20):
        assert friend_quote(reader) == spec.catalog["Friend"]
    else:
        with pytest.raises(Takeover, match="UnexpectedQuantity"):
            friend_quote(reader)
    native[spec.signals["FriendHeart"]] = []
    with pytest.raises(Takeover):
        friend_card(reader)


@pytest.mark.parametrize("width", [1280, 1680])
def test_compact_invoice_requires_the_same_purchase_and_surroundings(spec, width):
    texts = dict(popup_energy="12/180", popup_crystal="1,010", compact_cost="要用150 水晶购买吗？")
    reader, native = shop(spec, width, texts)
    shift = (width - 1280) // 2
    cards = {
        tier: dict(
            product="energy",
            currency="Crystal",
            tier=tier,
            **spec.catalog["Crystal"][tier],
            rect=(x + shift, 487, 22, 28),
        )
        for tier, x in [("II", 127), ("IV", 671)]
    }
    reader.offers = lambda **_: cards
    port = SimpleNamespace(source=Screen("store", {}), _step=None)
    ui = RefillUI(port)
    ui.origin = Screen("ready", dict(energy=12, capacity=180))
    ui.popup = True
    ui.pending, ui.rect = ui._shop(reader, "Crystal", "IV")
    with pytest.raises(Takeover):
        ui._invoice(reader, ui.pending)
    visible = {"II": dict(cards["II"])}

    def step(command, source, *, verify, restrict):
        assert command == "quote_crystal" and restrict == cards["IV"]["rect"]
        assert verify(reader)
        reader.offers = lambda **_: visible
        port.source = Screen("invoice", {})
        return port.source

    ui.step = step
    ui.reader = lambda: reader
    confirmed = ui.perform("quote_refill", ui.pending)
    confirmed.require(cost=150, gain=500, tier="IV", balance=1010, quantity=1)
    assert ui._invoice(reader, confirmed) == confirmed
    for key, bad in [
        ("popup_crystal", "1,011"),
        ("popup_crystal", ""),
        ("popup_energy", "11/180"),
        ("compact_cost", "要用150友情点购买吗？"),
        ("compact_cost", "要用151水晶购买吗？"),
        ("compact_cost", "要用1 50水晶购买吗？"),
        ("compact_cost", "要用150水晶购买×2吗？"),
    ]:
        old = texts[key]
        texts[key] = bad
        with pytest.raises(Takeover):
            ui._invoice(reader, confirmed)
        texts[key] = old
    for signal in ("Pay", "DeclineCrystal", "ShopTitle", "CrystalWallet", "ShopEnergy"):
        key = spec.signals[signal]
        saved = native.pop(key)
        with pytest.raises(Takeover):
            ui._invoice(reader, confirmed)
        native[key] = saved
    visible["II"]["rect"] = (0, 0, 22, 28)
    with pytest.raises(Takeover, match="ChangedShop"):
        ui._invoice(reader, confirmed)
    visible.clear()
    with pytest.raises(Takeover, match="ChangedShop"):
        ui._invoice(reader, confirmed)


@pytest.mark.parametrize(
    "channel,tier",
    [("Crystal", "I"), ("Crystal", "II"), ("Crystal", "III"), ("Friend", ""), ("Crystal", "IV")],
)
def test_popup_unsupported_tier_or_missing_neighbor_never_opens_quote(spec, channel, tier):
    reader, _ = shop(spec, 1280, dict(popup_energy="12/180", popup_crystal="1,010"))
    reader.offers = lambda **_: {
        "IV": dict(
            product="energy",
            currency="Crystal",
            tier="IV",
            **spec.catalog["Crystal"]["IV"],
            rect=(671, 487, 22, 28),
        )
    }
    source = Screen(
        "ready",
        dict(pool="normal", energy=12, capacity=180, price=9, size=10, target="Giant", floor="highest"),
    )
    calls = []

    def step(command, current, **kw):
        calls.append(command)
        if command in ("leave_ready", "close_shop"):
            return Screen("panel", dict(pool="normal", energy=12, capacity=180))
        if command == "open_shop":
            return Screen("method", {})
        assert command == "choose_shop"
        return Screen("store", {})

    ui = RefillUI(SimpleNamespace(source=source, _step=step, _prepare=lambda *_: source))
    ui.reader = lambda: reader
    ui.perform("find_refill", source, channel=channel, tier=tier).require(unavailable=channel)
    assert calls == ["leave_ready", "open_shop", "choose_shop", "close_shop"] and not ui.pending


@pytest.mark.parametrize("command", ["claim_mail", "pay_refill"])
def test_refill_requires_valid_permit_after_visual_check(command):
    calls = []
    screen = Screen("refill_confirm", dict(currency="Crystal"))

    def step(name, current, verify):
        view = SimpleNamespace(centered_control=lambda _: (1, 2, 3, 4))
        if verify(view):
            calls.append(name)
        raise Takeover("EndOfTest")

    ui = RefillUI(SimpleNamespace(source=screen, _step=step))
    ui.pending = screen
    ui.pay_button = (1, 2, 3, 4)
    ui._mail = ui._invoice = lambda *_: screen
    with pytest.raises(Takeover, match="MissingInputPermit"):
        ui.perform(command, screen)
    with pytest.raises(Takeover, match="EndOfTest"):
        ui.perform(command, screen, admit=lambda: False)
    assert not calls
