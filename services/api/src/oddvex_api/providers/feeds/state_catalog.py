"""State market catalogs: which markets a state's regulator has approved, and which
sportsbooks it has licensed.

Hard rule 6: a feature that depends on state law hides itself when the state or the rule
is unknown. So a lookup here always answers with a record, and for a missing state, an
invalid state, a state the provider does not list or a key it does not list, the
record's status is ``unknown`` and ``permitted`` is false. Exactly one status of each
record makes ``permitted`` true.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, ClassVar, Literal, Protocol, Self, runtime_checkable

from pydantic import model_validator

from .common import (
    Day,
    FeedProvider,
    FeedRecord,
    Key,
    SourceName,
    StateCode,
    TextBound,
    unknown_id,
)

MarketApproval = Literal["approved", "not_approved", "unknown"]
BookLicence = Literal["licensed", "not_licensed", "unknown"]


class _StateRecord(FeedRecord):
    """A record about one state. ``status`` is the one in force when the record was
    fetched (``fetched_at``); a change that takes effect later is reported once it has."""

    #: The statuses that permit. One element; a status added later permits nothing until
    #: it is listed here.
    _PERMITS: ClassVar[frozenset[str]] = frozenset()

    state: StateCode | None = None
    #: Each record narrows this to its own words.
    status: Annotated[str, TextBound(20)]
    regulator: SourceName | None = None

    @property
    def is_known(self) -> bool:
        return self.status != "unknown"

    @property
    def permitted(self) -> bool:
        """True only for the one status that permits. False for ``unknown``."""
        return self.status in self._PERMITS

    def _subject(self) -> tuple[str | None, ...]:
        """The keys that say what the record is about, besides the state."""
        raise NotImplementedError

    @model_validator(mode="after")
    def _state_and_subject_fit_the_status(self) -> Self:
        if self.is_known:
            if self.state is None or any(key is None for key in self._subject()):
                raise ValueError("a known status names its state and its subject")
        elif self.regulator is not None:
            raise ValueError("an unknown record names no regulator")
        return self


class StateMarketEntry(_StateRecord):
    """Whether one market of one league is approved for wagering in one state.

    ``effective_from`` is the date the status took effect; it is never in the future (a
    coming approval is reported as the status in force today).
    """

    _PERMITS: ClassVar[frozenset[str]] = frozenset({"approved"})

    league: Key | None = None
    market: Key | None = None
    status: MarketApproval
    effective_from: Day | None = None

    def _subject(self) -> tuple[str | None, ...]:
        return (self.league, self.market)

    @model_validator(mode="after")
    def _status_is_in_force(self) -> Self:
        if self.effective_from is not None:
            if not self.is_known:
                raise ValueError("an unknown record has no effective date")
            if self.effective_from > self.fetched_at.astimezone(UTC).date():
                raise ValueError("the status reported is the one in force when it was fetched")
        return self

    @classmethod
    def unknown(
        cls,
        provider: str,
        fetched_at: datetime,
        *,
        state: str | None = None,
        league: str | None = None,
        market: str | None = None,
    ) -> StateMarketEntry:
        return cls(
            provider=provider,
            provider_id=unknown_id(provider, "market", state, league, market),
            fetched_at=fetched_at,
            state=state,
            league=league,
            market=market,
            status="unknown",
        )


class StateBookEntry(_StateRecord):
    """Whether one sportsbook is licensed to take wagers in one state."""

    _PERMITS: ClassVar[frozenset[str]] = frozenset({"licensed"})

    sportsbook_key: Key | None = None
    status: BookLicence

    def _subject(self) -> tuple[str | None, ...]:
        return (self.sportsbook_key,)

    @classmethod
    def unknown(
        cls,
        provider: str,
        fetched_at: datetime,
        *,
        state: str | None = None,
        sportsbook_key: str | None = None,
    ) -> StateBookEntry:
        return cls(
            provider=provider,
            provider_id=unknown_id(provider, "book", state, sportsbook_key),
            fetched_at=fetched_at,
            state=state,
            sportsbook_key=sportsbook_key,
            status="unknown",
        )


@runtime_checkable
class StateCatalogProvider(FeedProvider, Protocol):
    """Regulator market catalogs and sportsbook licensing, by state."""

    def list_states(self) -> list[str]:
        """The state codes the provider holds a catalog for. Every other state is
        unknown."""
        ...

    def list_markets(self, state: str | None) -> list[StateMarketEntry]:
        """Every market row of one state, at most 2,000, each with a known status, its
        regulator, source and last-checked time (``as_of``).

        Unknown looks like ``[]``: no state, not a state, or a state that is not listed.
        The list is non-empty exactly for the states of ``list_states``.
        """
        ...

    def get_market_status(self, state: str | None, league: str, market: str) -> StateMarketEntry:
        """Always a record. Unknown looks like ``status="unknown"`` (``permitted`` false):
        no state, not a state, a state that is not listed, or a market that is not in the
        state's list. A market missing from a list is unknown, never approved."""
        ...

    def get_book_status(self, state: str | None, sportsbook_key: str) -> StateBookEntry:
        """Always a record. Unknown looks like ``status="unknown"`` (``permitted`` false)."""
        ...
