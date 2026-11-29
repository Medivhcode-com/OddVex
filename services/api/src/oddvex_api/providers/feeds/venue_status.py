"""Venue legal status by state: whether an exchange venue may be used in a state.

The registry of F40. Like the state catalog, a lookup always answers with a record, and
anything not listed is ``unknown`` with ``permitted`` false (hard rule 6).
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal, Protocol, Self, runtime_checkable

from pydantic import model_validator

from .common import FeedProvider, FeedRecord, Key, StateCode, unknown_id

VenueStatus = Literal["available", "restricted", "under_order", "unknown"]


class VenueStateStatus(FeedRecord):
    """The status of one venue in one state, as in force when the record was fetched.

    ``available``: the venue may be used there. ``restricted``: it may not, or only in
    part. ``under_order``: a regulator or court has ordered it to stop there.
    ``unknown``: nothing is held. Only ``available`` makes ``permitted`` true.
    """

    _PERMITS: ClassVar[frozenset[str]] = frozenset({"available"})

    venue_key: Key | None = None
    state: StateCode | None = None
    status: VenueStatus

    @property
    def is_known(self) -> bool:
        return self.status != "unknown"

    @property
    def permitted(self) -> bool:
        """True only for ``available``. False for ``unknown``."""
        return self.status in self._PERMITS

    @model_validator(mode="after")
    def _venue_and_state_fit_the_status(self) -> Self:
        if self.is_known and (self.state is None or self.venue_key is None):
            raise ValueError("a known status names its venue and its state")
        return self

    @classmethod
    def unknown(
        cls,
        provider: str,
        fetched_at: datetime,
        *,
        venue_key: str | None = None,
        state: str | None = None,
    ) -> VenueStateStatus:
        return cls(
            provider=provider,
            provider_id=unknown_id(provider, "venue", venue_key, state),
            fetched_at=fetched_at,
            venue_key=venue_key,
            state=state,
            status="unknown",
        )


@runtime_checkable
class VenueLegalStatusProvider(FeedProvider, Protocol):
    """Legal status of exchange venues, by state."""

    def list_venue_keys(self) -> list[str]:
        """The venues the registry covers, at most 50."""
        ...

    def get_status(self, venue_key: str, state: str | None) -> VenueStateStatus:
        """Always a record. Unknown looks like ``status="unknown"`` (``permitted`` false):
        no state, not a state, a venue that is not listed, or a pair nothing is held
        for."""
        ...

    def status_matrix(self) -> list[VenueStateStatus]:
        """One record for every venue of ``list_venue_keys`` and every one of the 51
        state codes, in venue then state order: at most 50 x 51 = 2,550 records. A pair
        nothing is held for is in the matrix as ``unknown``."""
        ...
