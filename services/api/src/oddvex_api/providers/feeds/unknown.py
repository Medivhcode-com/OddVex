"""The provider of each feed that knows nothing.

This is what every consumer gets while the ``data_feeds`` flag is off, and whenever no
source is connected for the data the application runs on. Every list is empty, every
single lookup is ``None`` and every state-dependent lookup is ``unknown``, so a feature
built on a feed hides its state-dependent content and says it cannot price.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime

from ..base import ProviderHealth
from .box_scores import BoxScore
from .exchange import ContractQuote, ExchangeContract, ExchangeVenue, FeeSchedule
from .house_rules import HouseRule
from .lineups import LineupStatus
from .slip_reader import SlipReading
from .state_catalog import StateBookEntry, StateMarketEntry
from .venue_status import VenueStateStatus

PROVIDER_NAME = "none"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class _Unknown:
    name = PROVIDER_NAME
    data_mode = "none"

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or _utc_now

    def now(self) -> datetime:
        now = self._clock()
        return now if now.tzinfo else now.replace(tzinfo=UTC)

    def health(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            data_mode=self.data_mode,
            status="down",
            checked_at=self.now(),
            detail="No data source is connected for this feed.",
        )


class UnknownLineups(_Unknown):
    def list_status(self, event_id: str) -> list[LineupStatus]:
        return []


class UnknownBoxScores(_Unknown):
    def get_box_score(self, event_id: str) -> BoxScore | None:
        return None


class UnknownHouseRules(_Unknown):
    def list_rules(
        self,
        sportsbook_key: str,
        league: str,
        market: str,
        state: str | None = None,
        on_date: date | None = None,
    ) -> list[HouseRule]:
        return []


class UnknownStateCatalog(_Unknown):
    def list_states(self) -> list[str]:
        return []

    def list_markets(self, state: str | None) -> list[StateMarketEntry]:
        return []

    def get_market_status(self, state: str | None, league: str, market: str) -> StateMarketEntry:
        return StateMarketEntry.unknown(
            self.name, self.now(), state=state, league=league, market=market
        )

    def get_book_status(self, state: str | None, sportsbook_key: str) -> StateBookEntry:
        return StateBookEntry.unknown(
            self.name, self.now(), state=state, sportsbook_key=sportsbook_key
        )


class UnknownExchange(_Unknown):
    def list_venues(self) -> list[ExchangeVenue]:
        return []

    def list_contracts(self, event_id: str, venue_key: str | None = None) -> list[ExchangeContract]:
        return []

    def get_contract(self, contract_id: str) -> ExchangeContract | None:
        return None

    def get_quote(self, contract_id: str) -> ContractQuote | None:
        return None

    def get_fee_schedule(self, contract_id: str, on_date: date | None = None) -> FeeSchedule | None:
        return None


class UnknownVenueStatus(_Unknown):
    def list_venue_keys(self) -> list[str]:
        return []

    def get_status(self, venue_key: str, state: str | None) -> VenueStateStatus:
        return VenueStateStatus.unknown(self.name, self.now(), venue_key=venue_key, state=state)

    def status_matrix(self) -> list[VenueStateStatus]:
        # No venue is listed, so the matrix of every venue and every state is empty.
        return []


class UnknownSlipReader(_Unknown):
    def read_slip(self, image: bytes, media_type: str) -> SlipReading | None:
        return None
