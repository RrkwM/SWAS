"""Translate confirmed native screen transitions into one short commission visit."""

from sw_core.contracts import Screen, Takeover, verify_energy
from sw_core.navigation import NavService
from sw_core.refill import RefillUI
from sw_core.vision import Reader


class MaaBattlePort:
    def __init__(self, device):
        self.device = device
        self.runtime = device.runtime
        self.spec = device.manifest.battle
        self.reset_visit()

    def reset_visit(self):
        self.single = None
        self.source = None
        self.quality_quote = None
        self.preparation = None
        self.scope = None
        self.refill = RefillUI(self)

    def _observe(self, frame, requested=None):
        if requested in self.spec.secondary:
            if frame.match([self.spec.scenes[requested]])[1]:
                return Screen(requested, {})
            raise Takeover("UnverifiedOverlay")
        screen = Reader(self.spec, frame).read()
        if screen.kind == "ready" and self.preparation:
            screen.require(**{k: self.preparation[k] for k in ("target", "floor", "price")})
            screen = Screen("ready", self.preparation | screen.fields)
        return screen

    def _step(self, name, source, *, verify=None, restrict=None, confirm=None):
        transition = self.spec.commands.get(name)
        if not transition or source.kind != transition.source or self.source != source:
            raise Takeover("InvalidTransition")
        self.source = None
        try:

            def confirmed(frame):
                return self._observe(frame, source.kind) == source and (
                    not verify or verify(Reader(self.spec, frame))
                )

            proof = self.runtime.checked(transition, confirmed, restrict=restrict, confirm=confirm)
            expected = next(t for t in transition.targets if self.spec.scenes[t] == proof.terminal)
            current = self._observe(self.runtime.observation(), expected)
            if current.kind == "gate" and "idle" in transition.targets:
                current = Screen("idle", {})
            if current.kind not in transition.targets or self.spec.scenes[current.kind] != proof.terminal:
                raise Takeover("ChangedAfterInput")
            if current.kind == "idle":
                manifest = self.device.manifest
                self.runtime.run(manifest.entry_for("observe"), set(manifest.pages.values()))
        except Exception:
            self.preparation = None
            raise
        self.source = current
        return current

    def peek(self):
        return self._observe(self.runtime.observation())

    def read(self):
        current = self.peek()
        if current.kind in {"idle", "unknown"}:
            # Returning from the inbox or a preparation panel can be a leg
            # of the same refill. Only visit/task boundaries replace that UI.
            self.preparation = None
            self.quality_quote = None
            self.scope = None
            NavService(self.device).go("portal")
            current = self._observe(self.runtime.observation())
            if current.kind != "gate":
                raise Takeover("MissingEntry")
        self.source = current
        if current.kind == "gate":
            current = self._step("reopen", current)
        if current.kind == "running" and current.fields.get("transition"):
            # The luck meter can advance before the round counter. Do not
            # authorize a click against either side of the victory animation.
            self.source = None
            wait = self.spec.waits["round_transition"]
            proof = self.runtime.run(wait.entry, {self.spec.scenes[k] for k in wait.targets})
            fresh = self.peek()
            if (
                fresh.kind not in wait.targets
                or self.spec.scenes[fresh.kind] != proof.terminal
                or fresh.fields.get("transition")
                or any(
                    fresh.fields.get(k) != current.fields.get(k) for k in ("target", "floor", "pool", "size")
                )
            ):
                raise Takeover("UnstableRoundTransition")
            current = self.source = fresh
        if current.kind == "panel":
            self.preparation = None
        return current

    def _prepare(self, source, target):
        wanted = self.spec.targets.get(target)
        if not wanted:
            raise Takeover("MissingTarget")
        if wanted.observation_only:
            raise Takeover("ObservationOnlyTarget")
        region = self.spec.regions[wanted.region]
        if source.fields.get("pool") and source.fields["pool"] != wanted.pool:
            source = self._step(region.switch, source)
        source.require(pool=wanted.pool)
        source.number("capacity", 1)
        source.number("energy")
        self.preparation = None
        stage = self._step(region.enter, source)
        if stage.kind == "full":
            return stage
        stage = self._select(stage, target, wanted)
        if wanted.level:
            return self._chapter(stage, target, wanted, source)
        stable = 0
        for _ in range(self.spec.max_scrolls):
            stage.require(target=target, region=wanted.region, cleared=True, fight=True)
            if not stage.fields.get("floor") or not stage.fields.get("rows"):
                raise Takeover("MissingFloorRows")
            stage.number("price", 1)
            after = self._step("probe_bottom", stage)
            stable = stable + 1 if after == stage else 0
            stage = after
            if stable >= 2:
                self.preparation = source.fields | stage.fields | dict(loot=wanted.loot, highest=True)
                return self._step("fight", stage)
        raise Takeover("UnstableFloorList")

    def _chapter(self, stage, target, wanted, source):
        from sw_core.gap import chapter_quote, same_quote

        step = self.spec.commands[wanted.fight]
        quote = chapter_quote(Reader(self.spec, self.runtime.observation()), wanted, step.control)
        box, price = quote
        self.preparation = source.fields | dict(
            target=target, floor=wanted.level, loot=wanted.loot, highest=True, cleared=True, price=price
        )
        return self._step(
            wanted.fight,
            stage,
            restrict=box,
            verify=lambda reader: same_quote(quote, chapter_quote(reader, wanted, step.control)),
        )

    def _select(self, stage, target, wanted):
        control = self.spec.commands[wanted.select].control
        previous = None
        for turn in range(self.spec.max_scrolls + 1):
            stage.require(region=wanted.region)
            if stage.fields.get("target") == target:
                return stage
            reader = Reader(self.spec, self.runtime.observation())
            if reader.locate(control):
                selected = self._step(wanted.select, stage, verify=lambda r: r.selectable(wanted))
                selected.require(target=target, region=wanted.region)
                return selected
            # A separate column scrolls the dungeons. Never press a nearby row
            # after reaching the end or losing the column's anchor.
            row = reader.match("stage_rows")
            if not row or row[0] == previous or turn == self.spec.max_scrolls:
                break
            previous = row[0]
            stage = self._step("more_stages", stage)
        raise Takeover("MissingTargetRow")

    def _start(self, source, admit):
        if not self.preparation or not admit:
            raise Takeover("StalePreparation")
        current = self._step("start", source, verify=lambda _: admit())
        self.preparation = None
        if current.kind == "full":
            return current
        current.require(**{key: source.fields[key] for key in ("target", "floor", "pool", "size")})
        if current.kind != "running" or current.number("done") > 1:
            raise Takeover("UnverifiedStart")
        verify_energy(
            source.number("energy"),
            source.number("capacity", 1),
            -source.number("price", 1),
            current.number("energy"),
        )
        return current

    def _preset(self, source):
        if source.kind == "result":
            source.require(sold=False)
        self.quality_quote = None
        self.scope = source.kind
        if source.kind == "bag":
            menu = self._step("open_menu", source)
            if "count" in menu.fields:
                raise Takeover("AlreadySelected")
            dialog = self._step("open_preset", menu)
            result = self._step("use_preset", dialog)
            if "count" not in result.fields:
                self._step("cancel_bag", result)
                raise Takeover("UnverifiedSelection")
            return Screen("selection", dict(result.fields, scope="bag", preset=True))
        selected = self._step("select_preset", source)
        if selected.fields.get("selected") is not True or selected.fields.get("sold"):
            self._step("cancel_preset", selected)
            raise Takeover("UnverifiedSelection")
        return selected

    def act(self, command, source, **params):
        if command in {"find_refill", "claim_mail", "quote_refill", "pay_refill", "leave_refill"}:
            return self.refill.perform(command, source, **params)
        if command == "prepare_single":
            from sw_core.gap import SingleRun

            self.single = SingleRun(self)
            return self.single.prepare(source, params["target"])
        if self.single and command in ("leave_single", "start_single", "close_single"):
            return self.single.act(command, source, admit=params.get("admit"))
        if command == "prepare":
            return self._prepare(source, params["target"])
        if command == "start":
            return self._start(source, params.get("admit"))
        if command == "leave":
            current = self._step("leave_" + source.kind, source)
            self.preparation = None
            if current.kind in ("floors", "chapter"):
                current = self._step("leave_" + current.kind, current)
            if current.kind == "panel":
                current = self._step("leave_panel", current)
            return current
        if command == "select_preset":
            return self._preset(source)
        if command in {"cancel_preset", "quote_sale", "confirm_sale", "accept_quality", "cancel_quality"}:
            source.require(scope=self.scope)
            native = self.source
            if native is None or any(source.fields.get(k) != v for k, v in native.fields.items()):
                raise Takeover("ChangedSale")
            if command == "confirm_sale":
                if native.kind != self.scope + "_quote":
                    raise Takeover("MissingSaleQuote")
                native.number("mana", 1)
                if self.scope == "bag":
                    native.number("count", 1)
                command = "confirm_" + self.scope
            if self.scope == "bag" and command in {"cancel_preset", "quote_sale"}:
                command = "cancel_bag" if command == "cancel_preset" else "quote_bag"
            # Only a direct quote -> warning transition in this live visit
            # authorizes a warning response. The service rechecks the ledger lock.
            if command in {"accept_quality", "cancel_quality"}:
                if (
                    native.kind != "quality"
                    or not self.quality_quote
                    or self.quality_quote.kind != self.scope + "_quote"
                ):
                    raise Takeover("MissingSaleQuote")
            self.quality_quote = None
            if command in {"confirm_bag", "confirm_result", "accept_quality"}:
                admit = params.get("admit")
                if not callable(admit):
                    raise Takeover("MissingInputPermit")
                dest = self._step(command, native, verify=lambda _: admit())
            else:
                dest = self._step(command, native)
            if dest.kind in {"bag_quote", "result_quote"}:
                return Screen("sale_confirm", dest.fields)
            if dest.kind == "quality":
                if native.kind != self.scope + "_quote":
                    raise Takeover("MissingSaleQuote")
                self.quality_quote = native
                return Screen(dest.kind, dest.fields | dict(scope=self.scope))
            return dest
        if command == "close_result":
            admit = params.get("admit")
            if not callable(admit) or not self.spec.commands[command].confirmation:
                raise Takeover("UnownedResult")

            def close(reader):
                reader.centered_control("Exit")
                return admit()

            def keep(frame):
                return Reader(self.spec, frame).verify_retention() and admit()

            return self._step(command, source, verify=close, confirm=keep)
        if command in {"minimize", "toggle", "open_bag"}:
            return self._step(command, source)
        raise Takeover("UnknownFarmAction")
