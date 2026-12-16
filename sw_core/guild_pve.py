"""Daily NPC permits. A challenge consists of two rounds and consumes exactly one sword."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sw_core.contracts import Takeover


@dataclass(frozen=True)
class NpcOptions:
    mode: str = "window"
    targets: str = ""
    daily_limit: int = 0

    def validate(self, catalog):
        if (
            self.mode not in ("window", "preview", "battle")
            or type(self.targets) is not str
            or type(self.daily_limit) is not int
            or not 0 <= self.daily_limit <= catalog["swords"]
        ):
            raise Takeover("InvalidNpcPolicy")
        parts = [k.strip() for k in self.targets.split(",")] if self.targets.strip() else []
        if any(
            not k.isascii() or not k.isdecimal() or not 1 <= len(k) <= 2 or k.startswith("0") for k in parts
        ):
            raise Takeover("InvalidNpcTargets")
        order = tuple(map(int, parts))
        if len(order) != len(set(order)) or (self.mode != "window" and not order):
            raise Takeover("InvalidNpcTargets")
        return order


@dataclass(frozen=True)
class Window:
    day: str
    due: datetime
    swords: int
    opponents: tuple[int, ...]

    def spent(self, catalog):
        total = catalog["swords"]
        if (
            self.due.utcoffset() is None
            or type(self.swords) is not int
            or not 0 <= self.swords <= total
            or not self.opponents
            or any(type(k) is not int or k <= 0 for k in self.opponents)
            or len(self.opponents) != len(set(self.opponents))
        ):
            raise Takeover("InvalidNpcWindow")
        return total - self.swords


@dataclass(frozen=True)
class Duel:
    """A proposed fight is still subject to the resource calibration gate."""

    before: Window
    target: int

    def permitted(self, options, catalog, now, *, used):
        order = options.validate(catalog)
        spent = self.before.spent(catalog)
        if (
            now.utcoffset() is None
            or self.before.day != now.date().isoformat()
            or self.before.due > now + timedelta(days=1)
            or type(self.target) is not int
            or type(used) is not int
            or not 0 <= used <= spent
        ):
            raise Takeover("StaleNpcWindow")
        return (
            options.mode == "battle"
            and spent < options.daily_limit
            and now + timedelta(minutes=catalog["entry_minutes"]) < self.before.due
            and self.target in self.before.opponents
            and self.target == order[0]
            and catalog["battle_calibrated"] is True
        )

    def settlement(self, rounds, after, catalog):
        """Validate ordered, per-opponent outcomes. A missing round cannot imply a win or loss."""
        before = self.before
        spent = before.spent(catalog)
        if (
            not before.swords
            or type(self.target) is not int
            or self.target not in before.opponents
            or before.day != after.day
            or after.spent(catalog) != spent + 1
            or abs((after.due - before.due).total_seconds()) > 8
            or len(rounds) != catalog["rounds"]
        ):
            raise Takeover("UnconfirmedNpcDebit")
        for i, result in enumerate(rounds, 1):
            if (
                type(result.number) is not int
                or result.number != i
                or type(result.opponent) is not int
                or result.opponent != self.target
                or result.outcome not in ("won", "lost", "draw")
            ):
                raise Takeover("UnconfirmedNpcRound")
        return dict(
            target=self.target,
            left=after.swords,
            spent=spent + 1,
            wins=sum(r.outcome == "won" for r in rounds),
            draws=sum(r.outcome == "draw" for r in rounds),
        )


@dataclass(frozen=True)
class Round:
    opponent: int
    number: int
    outcome: str


@dataclass(frozen=True)
class SubjugationOptions:
    mode: str = "window"

    def permitted(self, catalog):
        if self.mode not in ("window", "battle"):
            raise Takeover("InvalidSubjugationPolicy")
        return self.mode == "battle" and catalog["subjugation_calibrated"] is True
