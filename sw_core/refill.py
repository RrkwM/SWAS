"""Bind one validated offer to one native quote and one balance receipt."""

from sw_core.contracts import Screen, Takeover, verify_energy
from sw_core.navigation import NavService
from sw_core.vision import Reader, verify_shared_cross


def _value(reader, key):
    observed = reader.match(key)
    if not observed:
        raise Takeover("UnreadablePaymentField")
    return observed


def balances(reader, channel, *, popup=False):
    water = None if popup else reader.match("shop_energy")
    key = "balance_crystal" if channel == "Crystal" else "balance_friend"
    if not water:
        reader.centered_control("ShopTitle")
        reader.centered_control("ShopEnergy")
        reader.centered_control(channel + "Wallet")
        water = _value(reader, "popup_energy")
        if channel == "Crystal":
            key = "popup_crystal"
    return {"energy": int(water[1]), "capacity": int(water[2]), channel: int(_value(reader, key)[1])}


def friend_card(reader):
    title = reader.centered_control("FriendItem")
    icon = reader.centered_control("FriendHeart")
    if not title[0] <= icon[0] + icon[2] // 2 < title[0] + title[2]:
        raise Takeover("MismatchedFriendCard")
    item = dict(cost=int(_value(reader, "friend_cost")[1]), gain=int(_value(reader, "friend_gain")[1]))
    if item != reader.spec.catalog["Friend"]:
        raise Takeover("PriceChanged")
    return item, icon


def friend_quote(reader):
    # The native slider shows totals, not a pack count. Both must equal one unit.
    for signal in ("FriendPrice", "FriendBuy", "FriendClose"):
        reader.centered_control(signal)
    unit, _ = friend_card(reader)
    total = int(_value(reader, "friend_total")[1])
    credit = int(_value(reader, "friend_credit")[1])
    if total != unit["cost"] or credit != unit["gain"]:
        raise Takeover("UnexpectedQuantity")
    return unit


def invoice(reader, offer):
    # Currency and product are co-located in the same confirmation question.
    line = _value(reader, "invoice")
    currency = offer.fields["currency"]
    if not line[currency] or (currency != "Crystal" and not line["quantity"]):
        raise Takeover("AmbiguousInvoice")
    offer.require(
        cost=int(line["cost"]),
        tier=line["tier"] or "",
        gain=int(line["gain"]),
        quantity=int(line["quantity"] or 1),
    )
    return Screen("refill_confirm", dict(offer.fields))


class RefillUI:
    def __init__(self, port):
        self.port = port
        self.step = port._step
        self.origin = None
        self.pending = None
        self.before = None
        self.rect = None
        self.pay_button = None
        self.popup = False
        self.quoted_cards = None

    def reader(self):
        return Reader(self.port.spec, self.port.runtime.observation())

    def _back(self, screen, *, unavailable=None, balance=None):
        if screen.kind == "mailbox":
            self.step("close_mail", screen, verify=self._mail_layer)
            panel = self.port.read()
        else:
            panel = self.step(
                "close_shop", screen, verify=lambda r: not self.popup or r.centered_control("StoreX")
            )
        if panel.kind != "panel":
            raise Takeover("MissingReturnPanel")
        origin = self.origin
        ready = self.port._prepare(panel, origin.fields["target"])
        if ready.kind != "ready":
            raise Takeover("NoReturnQuote")
        ready.require(**{k: origin.fields[k] for k in ("pool", "capacity", "floor", "price", "target")})
        if ready.number("size") != origin.number("size"):
            ready = self.step("toggle", ready)
        ready.require(
            **{k: v for k, v in origin.fields.items() if k not in {"energy", "unavailable", "balance"}}
        )
        extra = {}
        if unavailable:
            extra["unavailable"] = unavailable
        if balance is not None:
            extra["balance"] = balance
        self.pending = None
        return Screen("ready", ready.fields | extra)

    def _verify_water(self, energy, capacity, delta=0):
        self.origin.require(capacity=capacity)
        return verify_energy(self.origin.number("energy"), capacity, delta, energy)

    def _compact(self, reader, offer):
        # Only the direct transition from an input-bound, fully read card may
        # use this short dialog. Require a surviving adjacent card in place.
        tier = offer.fields["tier"]
        if tier not in reader.spec.catalog["compact_tiers"] or tier not in self.quoted_cards:
            raise Takeover("UnboundPurchase")
        selected = self.quoted_cards[tier]
        offer.require(**{k: v for k, v in selected.items() if k != "rect"}, quantity=1)
        visible = reader.offers(locations=True)
        if (
            not visible
            or tier in visible
            or selected["rect"] != self.rect
            or any(self.quoted_cards.get(k) != v for k, v in visible.items())
        ):
            raise Takeover("ChangedShop")
        reader.centered_control("Pay")
        reader.centered_control("DeclineCrystal")
        money = balances(reader, "Crystal", popup=True)
        offer.require(cost=int(_value(reader, "compact_cost")[1]), balance=money["Crystal"])
        energy = self._verify_water(money["energy"], money["capacity"])
        if energy < offer.number("energy"):
            raise Takeover("ChangedBalance")
        return Screen("refill_confirm", offer.fields | dict(energy=energy))

    def _invoice(self, reader, offer):
        if self.quoted_cards is not None:
            return self._compact(reader, offer)
        confirm = invoice(reader, offer)
        # Some modals cover the footer. Check every visible balance again and
        # always require a complete receipt after payment.
        currency = offer.fields["currency"]
        money = reader.match("balance_crystal" if currency == "Crystal" else "balance_friend")
        if money:
            confirm.require(balance=int(money[1]))
        water = reader.match("shop_energy")
        if water:
            energy = self._verify_water(int(water[1]), int(water[2]))
            if energy < offer.number("energy"):
                raise Takeover("ChangedBalance")
            confirm = Screen(confirm.kind, confirm.fields | dict(energy=energy))
        return confirm

    @staticmethod
    def _mail_layer(reader):
        if not reader.has("InboxTitle") or not reader.has("InboxBody"):
            raise Takeover("MissingMailbox")
        # On wider screens the notice recognizer also sees the mailbox close key.
        # Only the same key is allowed, never a second close key on another layer.
        cross = reader.centered_control("CommonX")
        verify_shared_cross(
            cross, reader.frame.boxes(reader.spec.signals["InboxSharedX"]), "UnexpectedMailOverlay"
        )
        return True

    def _mail(self, reader):
        self._mail_layer(reader)
        water = _value(reader, "mail_energy")
        self._verify_water(int(water[1]), int(water[2]))
        if reader.match("mail_empty"):
            if reader.has("MailEnergy") or reader.has("Claim"):
                raise Takeover("AmbiguousMailbox")
            return None
        # Only the first complete row is eligible. Read its amount below its own icon.
        icon = reader.centered_control("MailEnergy")
        left, top, _, height = reader.centered_control("Claim")
        x, y, w, h = icon
        if left <= x + w or not y <= top + height // 2 < y + h:
            raise Takeover("MismatchedMailRow")
        amount = reader.match("mail_gain", icon)
        if not amount:
            raise Takeover("MissingMailAmount")
        return Screen(
            "refill_offer",
            dict(
                product="energy",
                currency="Mail",
                energy=int(water[1]),
                gain=int(amount[1]),
                cost=0,
                quantity=1,
            ),
        )

    def _shop(self, reader, channel, tier, *, cards=None):
        money = balances(reader, channel, popup=self.popup)
        if self.origin is not None:
            self._verify_water(money["energy"], money["capacity"])
        if self.before is not None:
            if money[channel] != self.before[channel] or money["capacity"] != self.before["capacity"]:
                raise Takeover("ChangedBalance")
            verify_energy(self.before["energy"], self.before["capacity"], 0, money["energy"])
        if channel == "Crystal":
            if cards is None:
                cards = reader.offers(locations=True)
            if tier not in cards:
                return None
            item = dict(cards[tier])
            rect = item.pop("rect")
            quantity = reader.match("crystal_quantity", rect)
            if not quantity and reader.match("option_quantity", rect):
                raise Takeover("AmbiguousQuantity")
            item["quantity"] = int(quantity[1]) if quantity else 1
            limit = reader.match("available", rect)
        else:
            item, rect = friend_card(reader)
            limit = reader.match("friend_available")
            if not limit:
                raise Takeover("MissingPurchaseLimit")
            item.update(
                product="energy",
                currency=channel,
                tier="",
                quantity=int(_value(reader, "friend_quantity")[1]),
            )
        if item["quantity"] != 1:
            raise Takeover("UnexpectedQuantity")
        if limit:
            item["remaining"] = int(limit[1])
        elif reader.match("option_limit", rect):
            raise Takeover("MissingPurchaseLimit")
        item.update(energy=money["energy"], balance=money[channel])
        return Screen("refill_offer", item), tuple(rect)

    def _find(self, source, channel, tier):
        if self.pending or source.kind != "ready" or not self.port.source:
            raise Takeover("UnresolvedRefill")
        self.port.source.require(**{k: v for k, v in source.fields.items() if k != "unavailable"})
        self.origin = source
        self.quoted_cards = None
        self.popup = False
        panel = self.step("leave_ready", self.port.source)
        self.port.preparation = None
        if panel.kind == "floors":
            panel = self.step("leave_floors", panel)
        if channel == "Mail":
            if panel.kind == "panel":
                panel = self.step("leave_panel", panel)
            if panel.kind != "idle":
                raise Takeover("MissingMailExit")
            NavService(self.port.device).go("home")
            mailbox = self.step(
                "visit_mail",
                panel,
                verify=lambda reader: reader.locate(self.port.device.manifest.pages["home"]),
            )
            self.pending = self._mail(self.reader())
            if not self.pending:
                return self._back(mailbox, unavailable=channel)
        else:
            if panel.kind == "idle":
                panel = self.port.read()
            panel.require(pool="normal")
            self._verify_water(panel.number("energy"), panel.number("capacity", 1))
            store = self.step("open_shop", panel)
            self.popup = store.kind == "method"
            if self.popup:
                store = self.step(
                    "choose_shop",
                    store,
                    verify=lambda r: r.centered_control("ChooseShop") and r.centered_control("ChooseMail"),
                )
            reader = self.reader()
            if self.popup and (channel == "Friend" or tier not in reader.spec.catalog["compact_tiers"]):
                # A slider has no verified final invoice. Only measured short-dialog
                # tiers can be tied back to this popup's original product card.
                return self._back(store, unavailable=channel)
            self.before = balances(reader, channel, popup=self.popup)
            product = self._shop(reader, channel, tier)
            if product is None:
                # A trailing view may already be past the last energy pack.
                direction = "scroll_right" if reader.offers() else "scroll_back"
                self.step(direction, store)
                product = self._shop(self.reader(), channel, tier)
            if not product:
                raise Takeover("MissingChosenTier")
            if self.popup and not self.reader().offers().keys() - {tier}:
                return self._back(store, unavailable=channel)
            if product[0].fields.get("remaining") == 0:
                return self._back(store, unavailable=channel)
            self.pending, self.rect = product
        return self.pending

    def perform(self, command, source, **params):
        if command == "find_refill":
            return self._find(source, **params)
        if self.pending != source:
            raise Takeover("UnboundPurchase")
        screen = self.port.source
        if command == "leave_refill":
            return self._back(screen)
        admit = params.get("admit")
        if command in {"claim_mail", "pay_refill"} and not callable(admit):
            raise Takeover("MissingInputPermit")
        if command == "claim_mail":
            mailbox = self.step(
                command, screen, verify=lambda reader: self._mail(reader) == source and admit()
            )
            water = _value(self.reader(), "mail_energy")
            observed = self._verify_water(int(water[1]), int(water[2]), source.number("gain", 1))
            ready = self._back(mailbox)
            if ready.number("energy") < observed:
                raise Takeover("UnconfirmedMail")
            self._verify_water(ready.number("energy"), ready.number("capacity", 1), source.number("gain"))
            return ready
        channel = source.fields["currency"]
        if command == "quote_refill":
            cards = None

            def verify(reader):
                nonlocal cards
                if self.popup and channel == "Crystal":
                    cards = reader.offers(locations=True)
                    if not cards.keys() - {source.fields["tier"]}:
                        return False
                return self._shop(reader, channel, source.fields["tier"], cards=cards) == (source, self.rect)

            dialog = self.step("quote_" + channel.lower(), screen, verify=verify, restrict=self.rect)
            reader = self.reader()
            if dialog.kind == "friend_invoice":
                source.require(**friend_quote(reader))
                # A slider is a selection screen, never a final payment invoice.
                raise Takeover("UnverifiedSlider")
            self.quoted_cards = cards
            self.pending = self._invoice(reader, source)
            self.pay_button = reader.centered_control("Pay")
            return self.pending
        if command != "pay_refill" or source.kind != "refill_confirm":
            raise Takeover("WrongTransaction")
        store = self.step(
            command,
            screen,
            verify=lambda reader: (
                self._invoice(reader, source) == source
                and reader.centered_control("Pay") == self.pay_button
                and admit()
            ),
        )
        receipt = balances(self.reader(), channel, popup=self.popup)
        balance = source.number("balance") - source.number("cost", 1)
        gain = source.number("gain", 1)
        if receipt[channel] != balance:
            raise Takeover("UnconfirmedCredit")
        observed = self._verify_water(receipt["energy"], receipt["capacity"], gain)
        if observed < source.number("energy") + gain:
            raise Takeover("UnconfirmedCredit")
        ready = self._back(store, balance=balance)
        if ready.number("energy") < observed:
            raise Takeover("UnconfirmedCredit")
        self._verify_water(ready.number("energy"), ready.number("capacity", 1), gain)
        return ready
