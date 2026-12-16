"""P2-09 to P2-14. Contracts between visual evidence and irreversible operations."""

from dataclasses import replace

import pytest
from msgspec.structs import replace as update

from sw_core.contracts import LedgerError, Policy, Screen, Takeover
from sw_core.services import Services
from sw_core.state import Batch, StateStore


class Script:
    def __init__(self, store, *steps):
        self.store = store
        self.steps = list(steps)
        self.calls = []
        self.last = None

    def act(self, command, source, **params):
        if self.last:
            assert self.last == source
        self.calls.append((command, params))
        expected, result = self.steps.pop(0)
        assert command == expected
        state = self.store.read()
        if command not in {"find_refill", "leave_refill"}:
            assert state.pending
        if command == "open_bag" or source.kind == "bag" or source.fields.get("scope") == "bag":
            assert state.pending == state.bag_lock
        if callable(result):
            result = result()
        self.last = result
        return result


CATALOG = {
    "Friend": {"cost": 500, "gain": 20},
    "Crystal": {"IV": {"cost": 150, "gain": 500}, "II": {"cost": 60, "gain": 200}},
}
ALLOW = Policy(20, True, True, 150, True, True, False, friend_refill=True, friend_budget=500)


def screen(kind, **fields):
    return Screen(kind, fields)


def change(s, **fields):
    return screen(s.kind, **(s.fields | fields))


@pytest.fixture
def store(tmp_path):
    return StateStore(tmp_path, "service")


def service(store, *steps, **policy):
    return Services(Script(store, *steps), store, replace(ALLOW, **policy), CATALOG)


READY = screen("ready", pool="normal", energy=70, capacity=120, price=9, size=10)
MAIL = screen("refill_offer", currency="Mail", product="energy", gain=10, cost=0, quantity=1, energy=70)
FRIEND = change(MAIL, currency="Friend", tier="", gain=20, cost=500, remaining=5, balance=800)
CRYSTAL = change(FRIEND, currency="Crystal", tier="IV", gain=500, cost=150)


def purchase(offer, **changes):
    credit = change(READY, energy=offer.fields["gain"] + 70, balance=800 - offer.fields["cost"])
    return [
        ("find_refill", offer),
        ("quote_refill", Screen("refill_confirm", offer.fields)),
        ("pay_refill", change(credit, **changes)),
    ]


def test_mail_one_letter_and_authority(store):
    assert not service(store, refill=False).refill(READY)
    assert not service(store, mail_refill=False, friend_refill=False, crystal_refill=False).refill(READY)
    assert not service(store).refill(change(READY, energy=90))
    with pytest.raises(Takeover):
        service(store).refill(change(READY, pool="dimension"))
    with pytest.raises(Takeover):
        service(store, refill_order=("Mail", "Mail")).refill(READY)
    steps = [("find_refill", MAIL), ("claim_mail", change(READY, energy=80))]
    port = service(store, *steps)
    assert port.refill(READY)
    assert port.port.calls[0][1] == {"channel": "Mail", "tier": ""}
    assert store.read().pending is None and not port.port.steps


def test_refill_chain_and_resume(store, tmp_path):
    mail_empty = ("find_refill", change(READY, unavailable="Mail"))
    first = service(store, mail_empty, *purchase(FRIEND))
    assert first.refill(READY)
    assert [p["channel"] for c, p in first.port.calls if c == "find_refill"] == ["Mail", "Friend"]
    new = StateStore(tmp_path, "service", require_existing=True)
    second = service(new, mail_empty, *purchase(CRYSTAL))
    assert second.refill(READY)
    assert second.port.calls[1][1] == {"channel": "Crystal", "tier": "IV"}
    assert not service(store, mail_empty).refill(READY)
    assert store.read().crystal_refill_spent == 150 and store.read().friend_spent == 500
    assert not service(store, refill_order=("Crystal", "Mail")).refill(READY)


def test_configured_order_and_no_downgrade(store):
    assert not service(store, crystal_budget=149, refill_order=("Crystal", "Friend")).refill(READY)
    steps = [("find_refill", change(CRYSTAL, balance=149)), ("leave_refill", READY)]
    assert not service(store, *steps, refill_order=("Crystal", "Mail")).refill(READY)
    tier = change(CRYSTAL, tier="II", gain=200, cost=60)
    assert service(store, *purchase(tier), refill_order=("Crystal", "Mail"), crystal_tier="II").refill(READY)
    assert store.read().crystal_refill_spent == 60


def test_friend_balance_too_low(store):
    steps = [("find_refill", change(FRIEND, balance=499)), ("leave_refill", READY)]
    assert service(store, *steps, *purchase(CRYSTAL), mail_refill=False).refill(READY)
    assert store.read().friend_spent == 0


@pytest.mark.parametrize(
    "offer",
    [
        change(CRYSTAL, cost=149),
        change(CRYSTAL, gain=300),
        change(CRYSTAL, currency="Friend"),
        change(CRYSTAL, tier="II"),
        change(CRYSTAL, product="wing"),
        change(CRYSTAL, product="dimension"),
        change(CRYSTAL, remaining=0),
        change(CRYSTAL, energy=72),
        change(CRYSTAL, quantity=True),
        change(CRYSTAL, balance=-1),
        READY,
        screen("unknown"),
    ],
)
def test_coupon_or_neighbour_is_not_a_safe_fallback(store, offer):
    with pytest.raises(Takeover):
        service(store, ("find_refill", offer), refill_order=("Crystal", "Mail")).refill(READY)
    assert not store.read().pending


@pytest.mark.parametrize("step", [0, 1])
def test_friend_preselected_maximum(store, step):
    steps = purchase(FRIEND)[: step + 1]
    steps[step] = (steps[step][0], change(steps[step][1], quantity=5))
    with pytest.raises(Takeover):
        service(store, *steps, mail_refill=False).refill(READY)
    assert not store.read().friend_spent


@pytest.mark.parametrize("changes", [{"energy": 568}, {"balance": 649}, {"pool": "dimension"}])
def test_inconclusive_payment_never_replayed(store, tmp_path, changes):
    with pytest.raises(Takeover):
        service(store, *purchase(CRYSTAL, **changes), refill_order=("Crystal",)).refill(READY)
    assert store.read().pending and not store.read().crystal_refill_spent
    with pytest.raises(LedgerError):
        service(StateStore(tmp_path, "service", require_existing=True)).refill(READY)


BATCH = Batch(
    "local",
    "online",
    "settling",
    task="farm",
    target="giant",
    floor="abyss",
    loot="rune",
    size=30,
    progress=15,
    wins=14,
    cost=9,
    started=100,
    pre_energy=300,
    pre_capacity=120,
    observed_at=450,
)
RESULT = screen(
    "result",
    target=BATCH.target,
    floor=BATCH.floor,
    pool="normal",
    size=30,
    progress=15,
    done=15,
    failed=1,
    sold=False,
)
FULL = screen("full", inventory="rune")
BAG = screen("bag", count=2159, display_total=2159)
AFTER = screen("bag", count=2148, display_total=2148)


def sell(scope, receipt, warning=False, accept=False):
    steps = [
        ("select_preset", screen("selection", scope=scope, preset=True, count=11)),
        ("quote_sale", screen("sale_confirm", scope=scope, count=11, mana=25825)),
    ]
    if warning:
        steps.append(("confirm_sale", screen("quality", scope=scope)))
        steps.append(("accept_quality" if accept else "cancel_quality", receipt))
    else:
        steps.append(("confirm_sale", receipt))
    return steps


@pytest.mark.parametrize(
    "batch,result",
    [
        (None, RESULT),
        (update(BATCH, ticket="foreign"), RESULT),
        (update(BATCH, mode="scout"), RESULT),
        (update(BATCH, status="running"), RESULT),
        (update(BATCH, wins=None), RESULT),
        (update(BATCH, floor=""), RESULT),
        (BATCH, change(RESULT, sold=True)),
        (BATCH, change(RESULT, done=14)),
        (BATCH, change(RESULT, failed=0)),
        (BATCH, change(RESULT, progress=14)),
        (BATCH, change(RESULT, target="other")),
        (BATCH, change(RESULT, size=10)),
        (BATCH, change(RESULT, floor="other")),
        (BATCH, Screen("running", RESULT.fields)),
    ],
)
def test_unowned_or_uncertain_result_zero_input(store, batch, result):
    state = store.save(update(store.read(), batch=batch))
    with pytest.raises(Takeover):
        service(store).settle(result, BATCH.ticket)
    assert store.read() == state


def test_off_or_wrong_loot(store):
    store.save(update(store.read(), batch=BATCH))
    assert service(store, sell_own_batch=False).settle(RESULT, BATCH.ticket)[0] == RESULT
    store.save(update(store.read(), batch=update(BATCH, loot="artifact")))
    assert service(store).settle(RESULT, BATCH.ticket)[0] == RESULT


def test_preset_sale_once(store):
    store.save(update(store.read(), batch=BATCH))
    sold = change(RESULT, sold=True)
    assert service(store, *sell("result", sold)).settle(RESULT, BATCH.ticket)[0] == sold
    assert store.read().batch.sale_done and not store.read().pending
    assert service(store).settle(sold, BATCH.ticket)[0] == sold
    with pytest.raises(Takeover):
        service(store).settle(RESULT, BATCH.ticket)


@pytest.mark.parametrize("selected", [False, True])
def test_result_can_prove_sale_without_quantity(store, selected):
    store.save(update(store.read(), batch=BATCH))
    selection = screen("selection", scope="result", preset=True, selected=selected)
    receipt = change(RESULT, sold=selected)
    steps = [("select_preset", selection)]
    if selected:
        steps.extend(
            [("quote_sale", screen("sale_confirm", scope="result", mana=123)), ("confirm_sale", receipt)]
        )
    else:
        steps.append(("cancel_preset", receipt))
    assert service(store, *steps).settle(RESULT, BATCH.ticket)[0] == receipt
    assert store.read().batch.sale_done is selected


@pytest.mark.parametrize(
    "fields", [{}, {"selected": True, "count": 0}, {"selected": False, "count": 3}, {"selected": 1}]
)
def test_incomplete_or_contradictory_selection(store, fields):
    store.save(update(store.read(), batch=BATCH))
    selection = screen("selection", scope="result", preset=True, **fields)
    with pytest.raises(Takeover):
        service(store, ("select_preset", selection)).settle(RESULT, BATCH.ticket)


@pytest.mark.parametrize("quantity", [0, 15, True])
def test_result_visible_quote_count_must_be_plausible(store, quantity):
    store.save(update(store.read(), batch=BATCH))
    selection = screen("selection", scope="result", preset=True, selected=True)
    confirm = screen("sale_confirm", scope="result", mana=1, count=quantity)
    with pytest.raises(Takeover):
        service(store, ("select_preset", selection), ("quote_sale", confirm)).settle(RESULT, BATCH.ticket)


@pytest.mark.parametrize("step", [0, 1])
def test_inventory_must_show_both_counts(store, step):
    steps = sell("bag", AFTER)[: step + 1]
    steps[step][1].fields.pop("count")
    steps[0][1].fields["selected"] = True
    with pytest.raises(Takeover):
        service(store, ("open_bag", BAG), *steps).clear(FULL)
    assert store.read().bag_lock


@pytest.mark.parametrize(
    "bad",
    [
        screen("selection", scope="result", preset=False, count=1),
        screen("selection", scope="bag", preset=True, count=1),
        screen("selection", scope="result", preset=True, count=15),
        screen("sale_confirm", scope="bag", count=11, mana=1),
        screen("sale_confirm", scope="result", count=12, mana=1),
        screen("sale_confirm", scope="result", count=11, mana=0),
        change(RESULT, sold=True, target="changed"),
        RESULT,
    ],
)
def test_sale_mismatch_locks_retries(store, bad):
    store.save(update(store.read(), batch=BATCH))
    steps = sell("result", RESULT)
    index = [s.kind for _, s in steps].index(bad.kind)
    steps[index] = steps[index][0], bad
    with pytest.raises(Takeover):
        service(store, *steps[: index + 1]).settle(RESULT, BATCH.ticket)
    assert store.read().pending and not store.read().batch.sale_done
    with pytest.raises(LedgerError):
        service(store).settle(RESULT, BATCH.ticket)


def test_full_only(store):
    with pytest.raises(Takeover):
        service(store, clear_on_full=False).clear(FULL)
    for invalid in [BAG, RESULT, screen("full"), screen("full", inventory="artifact")]:
        with pytest.raises(Takeover):
            service(store).clear(invalid)
    assert not store.read().bag_lock


@pytest.mark.parametrize("quality", [False, True])
def test_empty_selection_and_quality_cancel(store, quality):
    def steps(scope, receipt):
        if quality:
            return sell(scope, receipt, warning=True)
        return [
            ("select_preset", screen("selection", scope=scope, preset=True, count=0)),
            ("cancel_preset", receipt),
        ]

    store.save(update(store.read(), batch=BATCH))
    assert service(store, *steps("result", RESULT)).settle(RESULT, BATCH.ticket)[0] == RESULT
    assert not store.read().batch.sale_done
    with pytest.raises(Takeover, match="InventoryDuringBatch"):
        service(store).clear(FULL)
    store.save(update(store.read(), batch=None))
    with pytest.raises(Takeover, match="StillFull"):
        service(store, ("open_bag", BAG), *steps("bag", BAG)).clear(FULL)
    assert store.read().bag_lock


def test_bag_quality_accept_with_only_warning_identity(store):
    steps = [("open_bag", BAG), *sell("bag", AFTER, warning=True, accept=True)]
    assert service(store, *steps, allow_quality_warning=True).clear(FULL) == AFTER
    store.read().require_reconciled()


@pytest.mark.parametrize("crash", [True, False])
def test_bag_lock_survives_interruption_and_bad_count(store, tmp_path, crash):
    def receipt():
        competing = StateStore(tmp_path, "service", require_existing=True)
        for invoke in (lambda: service(competing).refill(READY), lambda: service(competing).clear(FULL)):
            with pytest.raises(LedgerError):
                invoke()
        if crash:
            raise Takeover("Interrupted")
        return change(AFTER, count=2149)

    with pytest.raises(Takeover):
        service(store, ("open_bag", BAG), *sell("bag", receipt)).clear(FULL)
    assert store.read().bag_lock
    with pytest.raises(LedgerError):
        service(store).clear(FULL)


@pytest.mark.parametrize(
    "changes", [dict(price=8), dict(size=30), dict(floor="other"), dict(target="changed")]
)
def test_no_paid_fallback_on_changed_quote(store, changes):
    earlier = change(READY, target="first", floor="top")
    steps = [("find_refill", change(earlier, unavailable="Mail", **changes))]
    with pytest.raises(Takeover):
        service(store, *steps).refill(earlier)
    assert store.read().pending is None


def test_inventory_not_reduced_keeps_lock(store):
    with pytest.raises(Takeover):
        service(store, ("open_bag", BAG), *sell("bag", BAG)).clear(FULL)
    assert store.read().bag_lock


def test_refuse_inconsistent_display_total(store):
    receipt = change(AFTER, display_total=2159)
    with pytest.raises(Takeover, match="InventoryMismatch"):
        service(store, ("open_bag", BAG), *sell("bag", receipt)).clear(FULL)
    assert store.read().bag_lock


def test_stale_frame_cannot_reserve_new_ledger(store):
    before = store.read()
    store.save(before)
    with pytest.raises(LedgerError, match="StaleService"):
        service(store).refill(READY, revision=before.revision)
    with pytest.raises(LedgerError, match="StaleService"):
        service(store).clear(FULL, revision=before.revision)


def test_filtered_inventory_count_and_total_both_decrease(store):
    bag = screen("bag", count=50, display_total=60)
    receipt = screen("bag", count=39, display_total=49)
    assert service(store, ("open_bag", bag), *sell("bag", receipt)).clear(FULL) == receipt
    store.read().require_reconciled()


@pytest.mark.parametrize("before", [screen("bag", count=12), change(BAG, display_total=2158)])
def test_missing_or_inconsistent_total_blocks_selection(store, before):
    with pytest.raises(Takeover):
        service(store, ("open_bag", before)).clear(FULL)
    assert store.read().bag_lock


def test_unlimited_crystal_pack_needs_no_quantity_or_remaining_label(store):
    offer = Screen(
        "refill_offer", {k: v for k, v in CRYSTAL.fields.items() if k not in {"quantity", "remaining"}}
    )
    assert service(store, *purchase(offer), refill_order=("Crystal",)).refill(READY)
    assert store.read().crystal_refill_spent == 150


@pytest.mark.parametrize("key,value", [("quantity", 2), ("quantity", 0), ("remaining", 0), ("remaining", 4)])
def test_crystal_optional_field_mismatch_rejected_at_confirmation(store, key, value):
    steps = purchase(CRYSTAL)
    steps[1] = ("quote_refill", change(steps[1][1], **{key: value}))
    run = service(store, *steps, refill_order=("Crystal",))
    with pytest.raises(Takeover):
        run.refill(READY)
    assert run.port.calls[-1][0] == "quote_refill" and store.read().pending


@pytest.mark.parametrize("channel", ["Mail", "Friend", "Crystal"])
@pytest.mark.parametrize(
    "capacity,tick,valid", [(120, 1, True), (120, 2, False), (70, 1, False), (69, 1, False), (69, 0, True)]
)
def test_refill_ticks_by_pre_action_capacity(store, channel, capacity, tick, valid):
    origin = change(READY, capacity=capacity)
    if channel == "Mail":
        steps = [("find_refill", MAIL), ("claim_mail", change(origin, energy=80 + tick))]
    else:
        offer = FRIEND if channel == "Friend" else CRYSTAL
        steps = purchase(offer, energy=70 + offer.fields["gain"] + tick, capacity=capacity)
    run = service(store, *steps, refill_order=(channel,))
    if valid:
        assert run.refill(origin)
        store.read().require_reconciled()
    else:
        with pytest.raises(Takeover, match="UnverifiedEnergy"):
            run.refill(origin)
        assert store.read().pending


@pytest.mark.parametrize("channel", ["Friend", "Crystal"])
@pytest.mark.parametrize("incorrect_change", [1, -1])
def test_currency_is_exact_even_when_tick_allowed(store, channel, incorrect_change):
    offer = FRIEND if channel == "Friend" else CRYSTAL
    steps = purchase(
        offer, energy=71 + offer.fields["gain"], balance=800 - offer.fields["cost"] + incorrect_change
    )
    with pytest.raises(Takeover):
        service(store, *steps, refill_order=(channel,)).refill(READY)
    snapshot = store.read()
    assert snapshot.pending and not snapshot.crystal_refill_spent and not snapshot.friend_spent


@pytest.mark.parametrize("observed,valid", [(91, True), (90, False), (92, False)])
def test_one_tick_for_whole_chain(store, observed, valid):
    first = ("find_refill", change(READY, energy=71, unavailable="Mail"))
    steps = purchase(change(FRIEND, energy=71), energy=observed)
    run = service(store, first, *steps)
    if valid:
        assert run.refill(READY)
        assert store.read().friend_spent == 500
    else:
        with pytest.raises(Takeover):
            run.refill(READY)
        assert store.read().pending


@pytest.mark.parametrize("at_offer", [True, False])
def test_natural_recovery_avoids_unneeded_payment(store, at_offer):
    origin = change(READY, energy=89)
    if at_offer:
        steps = [("find_refill", change(MAIL, energy=90)), ("leave_refill", change(origin, energy=90))]
    else:
        steps = [("find_refill", change(origin, energy=90, unavailable="Mail"))]
    run = service(store, *steps)
    assert not run.refill(origin)
    assert not run.port.steps and not store.read().pending


def test_tick_during_payment_dialog_does_not_trigger_unnecessary_purchase(store):
    steps = purchase(change(CRYSTAL, energy=89))
    steps[1] = ("quote_refill", change(steps[1][1], energy=90))
    run = service(store, *steps, refill_order=("Crystal",))
    with pytest.raises(Takeover, match="RefillNoLongerNeeded"):
        run.refill(change(READY, energy=89))
    assert run.port.calls[-1][0] == "quote_refill" and store.read().pending


@pytest.mark.parametrize("scope", ["result", "bag"])
@pytest.mark.parametrize("action", ["confirm_sale", "accept_quality"])
def test_sale_rechecks_reservation_on_input_frame(store, scope, action):
    steps = sell(scope, AFTER, warning=True, accept=True)
    if scope == "result":
        store.save(update(store.read(), batch=BATCH))
    else:
        steps.insert(0, ("open_bag", BAG))
    svc = service(store, *steps, allow_quality_warning=True)
    act = svc.port.act

    def before_click(command, source, **params):
        if command != action:
            return act(command, source, **params)
        state = store.read()
        changed = update(state, bag_lock="other") if scope == "bag" else update(state, batch=None)
        store.save(changed)
        params["admit"]()
        pytest.fail("Stale sale reached input")

    svc.port.act = before_click
    with pytest.raises(LedgerError, match="StaleService"):
        if scope == "result":
            svc.settle(RESULT, BATCH.ticket)
        else:
            svc.clear(FULL)
    assert store.read().pending


@pytest.mark.parametrize("change_lock", [True, False])
def test_bag_quality_approval_cannot_survive_transaction_change(store, change_lock):
    def switch():
        if change_lock:
            store.save(update(store.read(), bag_lock="other"))
            return screen("quality", scope="bag")
        return screen("quality", scope="result")

    steps = sell("bag", AFTER, warning=True, accept=True)
    steps[2] = ("confirm_sale", switch)
    run = service(store, ("open_bag", BAG), *steps, allow_quality_warning=True)
    with pytest.raises(Takeover):
        run.clear(FULL)
    assert run.port.calls[-1][0] == "confirm_sale" and store.read().bag_lock


def test_full_inventory_actual_count_pair_and_authorized_quality_dialog(store):
    steps = [
        ("open_bag", BAG),
        ("select_preset", screen("selection", scope="bag", preset=True, count=30)),
        ("quote_sale", screen("sale_confirm", scope="bag", count=30, mana=46574)),
        ("confirm_sale", screen("quality", scope="bag")),
        ("accept_quality", screen("bag", count=2129, display_total=2129)),
    ]
    result = service(store, *steps, allow_quality_warning=True).clear(FULL)
    result.require(count=2129, display_total=2129)
    store.read().require_reconciled()


def test_already_reconciled_ticket_has_no_sale_rights(store):
    store.save(update(store.read(), batch=BATCH, last_ticket=BATCH.ticket))
    with pytest.raises(Takeover, match="UnownedResult"):
        service(store).settle(RESULT, BATCH.ticket)
    assert not store.read().pending


@pytest.mark.parametrize("index", [0, 1, 2])
@pytest.mark.parametrize(
    "conflict", [dict(target="other"), dict(floor="other"), dict(progress=14), dict(sold=True)]
)
def test_visible_conflict_on_sale_dialog_blocks_input(store, index, conflict):
    store.save(update(store.read(), batch=BATCH))
    steps = sell("result", RESULT, warning=True, accept=True)[: index + 1]
    command, receipt = steps[index]
    steps[index] = (command, change(receipt, **conflict))
    with pytest.raises(Takeover):
        service(store, *steps, allow_quality_warning=True).settle(RESULT, BATCH.ticket)
    assert store.read().pending


@pytest.mark.parametrize("channel", ["Mail", "Crystal"])
@pytest.mark.parametrize("change_at_click", ["time", "revision"])
def test_refill_revalidates_permit_inside_final_input(store, channel, change_at_click):
    expired = False

    def clock():
        if expired:
            raise Takeover("ReinspectBeforeCommit")

    steps = [("find_refill", MAIL)] if channel == "Mail" else purchase(CRYSTAL)[:2]
    svc = service(store, *steps, refill_order=(channel,))
    act = svc.port.act

    def before_click(command, source, **params):
        nonlocal expired
        if command not in ("pay_refill", "claim_mail"):
            return act(command, source, **params)
        if change_at_click == "time":
            expired = True
        else:
            store.save(update(store.read(), foreground={"Other": 10}))
        params["admit"]()
        pytest.fail("Expired payment reached input")

    svc.port.act = before_click
    with pytest.raises(Takeover, match="ReinspectBeforeCommit|StaleService"):
        svc.refill(READY, before_payment=clock)
    assert store.read().pending and not store.read().crystal_refill_spent
