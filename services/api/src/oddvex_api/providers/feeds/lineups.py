"""Lineups and news: expected and confirmed lineups, injury reports, news and weather.

A record is a status, a source name and times. It never holds a headline or article
text. The vocabulary is the one the snapshot archive stores (``archive/capture.py``,
``StatusKind`` and ``StatusValue``); a test pins the two equal.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from .common import FeedProvider, FeedRecord, Key

LineupKind = Literal["lineup", "injury", "news", "weather"]
LineupValue = Literal[
    "expected",
    "confirmed",
    "out",
    "doubtful",
    "questionable",
    "probable",
    "active",
    "reported",
    "unknown",
]


class LineupStatus(FeedRecord):
    """One status of one subject of an event: a player (``team_id`` and ``player_id``), a
    team (``team_id`` only) or the event itself (neither; weather, for example).

    Always a statement by a source at a time: ``source`` and ``as_of`` are present, also
    when the source itself says ``unknown``. Here ``as_of`` is when the source reported
    this status. Neither it nor ``provider_id`` changes while the status is unchanged:
    the archive stores a new row whenever one of them differs from the stored row.
    """

    event_id: Key
    team_id: Key | None = None
    player_id: Key | None = None
    kind: LineupKind
    status: LineupValue

    def archive_values(self) -> dict[str, Any]:
        """Exactly the fields of ``archive.capture.StatusRecord``, so that a consumer
        (F17) can store it: ``StatusRecord(**record.archive_values())``."""
        return {
            "provider": self.provider,
            "provider_id": self.provider_id,
            "fetched_at": self.fetched_at,
            "event_id": self.event_id,
            "team_id": self.team_id,
            "player_id": self.player_id,
            "kind": self.kind,
            "status": self.status,
            "source": self.source,
            "reported_at": self.as_of,
        }


@runtime_checkable
class LineupNewsProvider(FeedProvider, Protocol):
    """Lineup, injury, news and weather status of an event."""

    def list_status(self, event_id: str) -> list[LineupStatus]:
        """The current status records of one event: at most 200, and at most one per
        (team, player, kind).

        Unknown looks like ``[]``: nothing is known about the event (not covered, too
        early, unknown id). A subject without a record is unknown, never "confirmed" or
        "active" by omission.
        """
        ...
