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
