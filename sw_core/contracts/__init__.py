"""Values shared by the host, the navigation graph and offline controllers."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from sw_core.resources import Manifest


class Fault(Exception):
    """Only stable machine-readable identifiers cross the host boundary."""


class UnknownPage(Fault):
    pass


class Stuck(Fault):
    pass


class Takeover(Fault):
    pass


class LedgerError(Takeover):
    pass


class CaptureError(Stuck):
    pass


@dataclass(frozen=True)
class Evidence:
    entry: str
    nodes: tuple[str, ...]
    frames: int

    @property
    def terminal(self) -> str:
        return self.nodes[-1]


class Pipeline(Protocol):
    @property
    def manifest(self) -> "Manifest": ...

    def run(self, entry: str, expected: set[str]) -> Evidence: ...


@dataclass(frozen=True)
class Policy:
    mana_percent: int
    refill: bool
    crystal_refill: bool
    crystal_budget: int
    sell_own_batch: bool
    clear_on_full: bool
    allow_quality_warning: bool
    handle_common_popups: bool = False
    refill_order: tuple[str, ...] = ("Mail", "Friend", "Crystal")
    mail_refill: bool = True
    friend_refill: bool = False
    crystal_tier: str = "IV"
    friend_budget: int = 0
    reserve: int = 0

    def permits_mana(self, balance: int, cost: int, spent: int = 0) -> bool:
        """Balance is measured at the beginning of this round."""
        return (
            0 <= self.mana_percent <= 100
            and balance > 0
            and cost >= 0
            and spent >= 0
            and 100 * (spent + cost) < balance * self.mana_percent
        )

    def permits_crystals_for_refill(self, balance: int, price: int, spent: int) -> bool:
        return (
            self.refill
            and self.crystal_refill
            and spent >= 0
            and 0 < price <= balance
            and spent + price <= self.crystal_budget
        )


@dataclass(frozen=True)
class Screen:
    """Normalized observations of one frame. Absence never means zero or off."""

    kind: str
    fields: dict[str, int | str | bool]

    def require(self, **checks):
        for key, wanted in checks.items():
            got = self.fields.get(key)
            if type(got) is not type(wanted) or got != wanted:
                raise Takeover("ObservationMismatch")
        return self

    def number(self, key: str, minimum: int = 0) -> int:
        value = self.fields.get(key)
        if type(value) is not int or value < minimum:
            raise Takeover("InvalidNumber")
        return value

    def flag(self, key: str) -> bool:
        value = self.fields.get(key)
        if type(value) is not bool:
            raise Takeover("MissingState")
        return value


def verify_energy(before: int, capacity: int, delta: int, observed: int) -> int:
    """One transaction may span a single recovery tick below the pre-action cap."""
    if (
        any(type(v) is not int for v in (before, capacity, delta, observed))
        or before < 0
        or capacity <= 0
        or observed < 0
        or before + delta < 0
        or not before + delta <= observed <= before + delta + int(before < capacity)
    ):
        raise Takeover("UnverifiedEnergy")
    return observed


class BattlePort(Protocol):
    def read(self) -> Screen: ...

    def act(self, command: str, source: Screen, **params) -> Screen: ...
