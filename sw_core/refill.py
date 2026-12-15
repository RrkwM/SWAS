"""Bind one validated offer to one native quote and one balance receipt."""

from sw_core.contracts import Screen, Takeover, verify_energy
from sw_core.navigation import NavService
from sw_core.vision import Reader


def _value(reader, key):
    observed = reader.match(key)
    if not observed:
        raise Takeover("UnreadablePaymentField")
    return observed


def balances(reader, channel):
    water = _value(reader, "shop_energy")
    key = "balance_crystal" if channel == "Crystal" else "balance_friend"
    return {"energy": int(water[1]), "capacity": int(water[2]), channel: int(_value(reader, key)[1])}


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

    def reader(self):
        return Reader(self.port.spec, self.port.runtime.observation())

    def _back(self, screen, *, unavailable=None, balance=None):
        if screen.kind == "mailbox":
            self.step("close_mail", screen)
            panel = self.port.read()
        else:
            panel = self.step("close_shop", screen)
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

    def _invoice(self, reader, offer):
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

    def _mail(self, reader):
        water = _value(reader, "mail_energy")
        self._verify_water(int(water[1]), int(water[2]))
        if reader.match("mail_empty") and not reader.match("mail_gain"):
            return None
        amount = _value(reader, "mail_gain")
        button = reader.centered_control("Claim")
        if not button or not reader.has("InboxBody"):
            raise Takeover("MissingMailRow")
        bounds = reader.spec.reads["mail_gain"].roi
        left, top, w, h = button
        if not (
            bounds[1] <= top < top + h <= bounds[1] + bounds[3]
            and left > reader.frame.width // 2 + bounds[0] + bounds[2]
        ):
            raise Takeover("MismatchedMailRow")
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

    def _shop(self, reader, channel, tier):
        money = balances(reader, channel)
        if self.origin is not None:
            self._verify_water(money["energy"], money["capacity"])
        if self.before is not None:
            if money[channel] != self.before[channel] or money["capacity"] != self.before["capacity"]:
                raise Takeover("ChangedBalance")
            verify_energy(self.before["energy"], self.before["capacity"], 0, money["energy"])
        if channel == "Crystal":
            item = reader.offers(locations=True).get(tier)
            if item is None:
                return None
            rect = item.pop("rect")
            quantity = reader.match("crystal_quantity", rect)
            if not quantity and reader.match("option_quantity", rect):
                raise Takeover("AmbiguousQuantity")
            item["quantity"] = int(quantity[1]) if quantity else 1
        else:
            _value(reader, "friend_currency")
            rect = reader.locate(reader.spec.signals["FriendItem"])
            if not rect:
                raise Takeover("MissingFriendQuote")
            item = dict(
                product="energy",
                currency=channel,
                tier="",
                cost=int(_value(reader, "friend_cost")[1]),
                gain=int(_value(reader, "friend_gain")[1]),
                quantity=int(_value(reader, "friend_quantity")[1]),
            )
        limit = reader.match("available" if channel == "Crystal" else "friend_available", rect)
        if item["quantity"] != 1:
            raise Takeover("UnexpectedQuantity")
        if limit:
            item["remaining"] = int(limit[1])
        elif channel != "Crystal" or reader.match("option_limit", rect):
            raise Takeover("MissingPurchaseLimit")
        item.update(energy=money["energy"], balance=money[channel])
        return Screen("refill_offer", item), tuple(rect)

    def _find(self, source, channel, tier):
        if self.pending or source.kind != "ready" or not self.port.source:
            raise Takeover("UnresolvedRefill")
        self.port.source.require(**{k: v for k, v in source.fields.items() if k != "unavailable"})
        self.origin = source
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
            reader = self.reader()
            self.before = balances(reader, channel)
            product = self._shop(reader, channel, tier)
            if product is None:
                # A trailing view may already be past the last energy pack.
                direction = "scroll_right" if reader.offers() else "scroll_back"
                self.step(direction, store)
                product = self._shop(self.reader(), channel, tier)
            if not product:
                raise Takeover("MissingChosenTier")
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
        if command == "claim_mail":
            mailbox = self.step(command, screen, verify=lambda reader: self._mail(reader) == source)
            water = _value(self.reader(), "mail_energy")
            observed = self._verify_water(int(water[1]), int(water[2]), source.number("gain", 1))
            ready = self._back(mailbox)
            if ready.number("energy") < observed:
                raise Takeover("UnconfirmedMail")
            self._verify_water(ready.number("energy"), ready.number("capacity", 1), source.number("gain"))
            return ready
        channel = source.fields["currency"]
        if command == "quote_refill":

            def verify(reader):
                return self._shop(reader, channel, source.fields["tier"]) == (source, self.rect)

            self.step("quote_" + channel.lower(), screen, verify=verify, restrict=self.rect)
            reader = self.reader()
            self.pending = self._invoice(reader, source)
            self.pay_button = reader.centered_control("Pay")
            return self.pending
        if command != "pay_refill" or source.kind != "refill_confirm":
            raise Takeover("WrongTransaction")
        store = self.step(
            command,
            screen,
            verify=lambda reader: (
                self._invoice(reader, source) == source and reader.centered_control("Pay") == self.pay_button
            ),
        )
        receipt = balances(self.reader(), channel)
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
