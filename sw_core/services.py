"""Inline, single-transaction responses to a verified energy or inventory block."""

from secrets import token_hex

from msgspec.structs import replace

from sw_core.contracts import BattlePort, LedgerError, Policy, Screen, Takeover, verify_energy
from sw_core.state import Batch, Ledger, StateStore


def _check(screen: Screen, kind: str, **evidence) -> Screen:
    if screen.kind != kind:
        raise Takeover("UnexpectedServiceScreen")
    return screen.require(**evidence)


def _batch_result(screen: Screen, batch: Batch, sold: bool):
    _check(
        screen,
        "result",
        target=batch.target,
        floor=batch.floor,
        pool=batch.pool,
        size=batch.size,
        progress=batch.progress,
        done=batch.progress,
        failed=batch.progress - batch.wins,
        sold=sold,
    )


class Services:
    def __init__(self, port: BattlePort, store: StateStore, policy: Policy, catalog: dict):
        self.port = port
        self.store = store
        self.policy = policy
        self.catalog = catalog

    def _begin(self, revision=None) -> Ledger:
        state = self.store.read()
        state.require_reconciled()
        if revision is not None and state.revision != revision:
            raise LedgerError("StaleService")
        return state

    def _act(self, state: Ledger, command: str, source: Screen, **params) -> Screen:
        # Another worker may have claimed the profile since the last visual check.
        if self.store.read() != state:
            raise LedgerError("StaleService")
        return self.port.act(command, source, **params)

    def _commit(self, reserved: Ledger, command: str, quote: Screen, before_payment=None) -> Screen:
        def admit():
            if before_payment:
                before_payment()
            if self.store.read() != reserved:
                raise LedgerError("StaleService")
            return True

        admit()
        return self.port.act(command, quote, admit=admit)

    def _reserve(self, state: Ledger, purpose: str, *, bag=False) -> Ledger:
        # Never clear this marker on exceptions. Only observed receipts may release it.
        token = purpose + "/" + token_hex(12)
        return self.store.save(replace(state, pending=token, bag_lock=token if bag else None))

    def _price(self, channel: str, tier: str) -> tuple[int, int]:
        try:
            record = self.catalog[channel]
            if tier:
                record = record[tier]
            cost, gain = record["cost"], record["gain"]
        except (TypeError, KeyError) as exc:
            raise Takeover("MissingProduct") from exc
        if any(type(value) is not int or value <= 0 for value in (cost, gain)):
            raise Takeover("InvalidProduct")
        return cost, gain

    def refill(self, source: Screen, *, before_payment=None, final_budget=False, revision=None) -> bool:
        """Visit enabled channels in order. Return to the planner after a single credit."""
        state = self._begin(revision)
        p = self.policy
        if p.refill is not True:
            return False
        if state.batch:
            raise Takeover("RefillDuringBatch")
        _check(source, "ready", pool="normal")
        initial = energy = source.number("energy")
        capacity = source.number("capacity", 1)
        basis = {
            key: value
            for key, value in source.fields.items()
            if key not in ("unavailable", "balance", "energy")
        }
        required = (
            source.number("price", 1) * source.number("size", 1) + p.reserve + sum(state.foreground.values())
        )

        def observe(frame: Screen, delta: int = 0):
            # Count at most one tick across ALL intermediate frames, including channel fallback.
            nonlocal energy
            if "capacity" in frame.fields:
                frame.require(capacity=capacity)
            observed = verify_energy(initial, capacity, delta, frame.number("energy"))
            if observed < energy + delta:
                raise Takeover("UnverifiedEnergy")
            energy = observed

        if energy >= required:
            return False
        enabled = {"Mail": p.mail_refill, "Friend": p.friend_refill, "Crystal": p.crystal_refill}
        if len(set(p.refill_order)) != len(p.refill_order) or set(p.refill_order) - enabled.keys():
            raise Takeover("InvalidRefillOrder")
        for channel in p.refill_order:
            if energy >= required:
                return False
            if enabled[channel] is not True:
                continue
            if before_payment:
                before_payment()
            tier = ""
            if channel == "Crystal":
                tier = p.crystal_tier
                if not tier:
                    raise Takeover("MissingTier")
            if channel != "Mail":
                cost, gain = self._price(channel, tier)
                if channel == "Crystal":
                    if state.crystal_refill_spent + cost > p.crystal_budget:
                        return False
                    if (
                        final_budget
                        and state.crystal_refill_spent + cost == p.crystal_budget
                        and energy + gain < required
                    ):
                        return False
                elif state.friend_spent + cost > p.friend_budget:
                    continue
            offer = self._act(state, "find_refill", source, channel=channel, tier=tier)
            observe(offer)
            if offer.kind == "ready":
                source = offer.require(**basis, unavailable=channel)
                continue
            details = dict(product="energy", currency=channel)
            _check(offer, "refill_offer", **details)
            if energy >= required:
                # Recovery satisfied the shortfall while the panel opened.
                observe(_check(self._act(state, "leave_refill", offer), "ready", **basis))
                return False
            if channel != "Crystal" or "quantity" in offer.fields:
                offer.require(quantity=1)
            if channel == "Mail":
                gain = offer.number("gain", 1)
                offer.require(cost=0)
                state = self._reserve(state, f"{channel}/{energy}/{gain}")
                credit = self._commit(state, "claim_mail", offer, before_payment)
                observe(_check(credit, "ready", pool="normal"), gain)
                self.store.save(replace(state, pending=None))
                return True
            balance = offer.number("balance")
            details.update(tier=tier, balance=balance, cost=cost, gain=gain)
            if channel != "Crystal":
                details["remaining"] = offer.number("remaining", 1)
            elif "remaining" in offer.fields:
                offer.number("remaining", 1)
            offer.require(**details)
            if balance < cost:
                source = _check(self._act(state, "leave_refill", offer), "ready", **basis)
                observe(source)
                if channel == "Crystal":
                    return False
                continue
            crystal, friend = state.crystal_refill_spent, state.friend_spent
            if channel == "Crystal":
                if not p.permits_crystals_for_refill(balance, cost, crystal):
                    raise Takeover("RefillBudget")
                crystal += cost
            else:
                friend += cost
            state = self._reserve(state, f"{channel}/{tier}/{balance}/{cost}/{energy}/{gain}")
            confirm = self._act(state, "quote_refill", offer)
            _check(confirm, "refill_confirm", **details)
            if channel != "Crystal" or "quantity" in confirm.fields:
                confirm.require(quantity=1)
            if "remaining" in confirm.fields:
                left = confirm.number("remaining", 1)
                if "remaining" in offer.fields:
                    offer.require(remaining=left)
            observe(confirm)
            if energy >= required:
                # The quote is already open. Never pay after the deficit disappears.
                raise Takeover("RefillNoLongerNeeded")
            credit = self._commit(state, "pay_refill", confirm, before_payment)
            observe(_check(credit, "ready", pool="normal", balance=balance - cost), gain)
            self.store.save(replace(state, pending=None, crystal_refill_spent=crystal, friend_spent=friend))
            return True
        return False

    def settle(self, source: Screen, ticket: str, *, revision=None) -> tuple[Screen, Ledger]:
        """Return the exact committed revision, never a later unrelated read."""
        state = self._begin(revision)
        batch = state.batch
        if (
            not batch
            or batch.mode != "online"
            or batch.status != "settling"
            or not all(value.strip() for value in (batch.ticket, batch.task, batch.target, batch.floor))
            or batch.ticket != ticket
            or ticket == state.last_ticket
            or batch.wins is None
            or not 0 <= batch.wins <= batch.progress
            or not 0 < batch.progress <= batch.size
        ):
            raise Takeover("UnownedResult")
        _batch_result(source, batch, batch.sale_done)
        if (
            batch.sale_done
            or batch.loot != "rune"
            or not batch.wins
            or self.policy.sell_own_batch is not True
        ):
            return source, state
        state = self._reserve(state, "settlement")
        receipt, count = self._sell(state, source, batch.wins)
        sold = count != 0  # A positive preset and sale stamp can prove a sale without a counter.
        _batch_result(receipt, batch, sold)
        saved = self.store.save(replace(state, batch=replace(batch, sale_done=sold), pending=None))
        return receipt, saved

    def clear(self, source: Screen, *, revision=None) -> Screen:
        state = self._begin(revision)
        _check(source, "full", inventory="rune")
        if state.batch is not None:
            raise Takeover("InventoryDuringBatch")
        if self.policy.clear_on_full is not True:
            raise Takeover("BagPermission")
        state = self._reserve(state, "inventory", bag=True)
        bag = _check(self._act(state, "open_bag", source), "bag")
        before = bag.number("count", 1)
        total = bag.number("display_total", 1)
        if total < before:
            raise Takeover("InventoryMismatch")
        receipt, count = self._sell(state, bag, before)
        if not count:
            raise Takeover("StillFull")
        # The denominator is the total number of runes, not a fixed capacity.
        _check(receipt, "bag", count=before - count)
        if receipt.number("display_total") != total - count:
            raise Takeover("InventoryMismatch")
        self.store.save(replace(state, pending=None, bag_lock=None))
        return receipt

    def _sell(self, state: Ledger, source: Screen, maximum: int) -> tuple[Screen, int | None]:
        """Zero means cancelled. Only a result sale can have an unreported quantity."""
        scope = source.kind

        def verify_origin(screen):
            if scope == "result":
                for key in ("target", "pool", "floor", "size", "progress", "done", "failed", "sold", "luck"):
                    if key in screen.fields:
                        source.require(**{key: screen.fields[key]})

        selection = self._act(state, "select_preset", source)
        _check(selection, "selection", scope=scope, preset=True)
        verify_origin(selection)
        count = None
        if scope == "bag" or "count" in selection.fields:
            count = selection.number("count")
            if count > maximum:
                raise Takeover("InvalidSelection")
            selected = count > 0
            if "selected" in selection.fields:
                selection.require(selected=selected)
        else:
            selected = selection.flag("selected")
        if not selected:
            return self._act(state, "cancel_preset", selection), 0
        confirm = self._act(state, "quote_sale", selection)
        _check(confirm, "sale_confirm", scope=scope)
        verify_origin(confirm)
        if scope == "bag" or "count" in confirm.fields:
            count = _verify_count(confirm, count, maximum)
        mana = confirm.number("mana", 1)
        receipt = self._commit(state, "confirm_sale", confirm)
        if receipt.kind == "quality":
            # The warning immediately follows our quote under the same persisted lock.
            # It normally omits both numbers. Recheck any it does show.
            receipt.require(scope=scope)
            verify_origin(receipt)
            if "mana" in receipt.fields:
                receipt.require(mana=mana)
            if "count" in receipt.fields:
                count = _verify_count(receipt, count, maximum)
            if self.policy.allow_quality_warning is not True:
                return self._act(state, "cancel_quality", receipt), 0
            receipt = self._commit(state, "accept_quality", receipt)
        return receipt, count


def _verify_count(screen: Screen, prior: int | None, maximum: int) -> int:
    observed = screen.number("count", 1)
    if observed > maximum or (prior is not None and observed != prior):
        raise Takeover("InconsistentSaleCount")
    return observed
