"""Provider records and stored rows as the plain JSON data the methods take (P0.2).

Each encoder keeps every record in provider order, every book included, with times at full
precision in the form the API itself writes them. A method's input is exactly this data, so
a provenance object carries what the calculation was given and nothing needs decoding:
``json.loads(json.dumps(x)) == x`` for every value built here (a test checks it).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from ..providers import Event, GameLogEntry, LineSeries, OddsSnapshot, PropOffer


def iso(moment: datetime | None) -> str | None:
    """A time as the API writes it (``2026-03-14T19:30:00Z``, microseconds when set): the
    same text pydantic writes for a UTC time, without its per-call overhead (a test checks
    both agree)."""
    return None if moment is None else moment.isoformat().replace("+00:00", "Z")


def number(value: Decimal | None) -> str | None:
    """A stored decimal as text, exactly as stored."""
    return None if value is None else str(value)


def quotes(snapshots: Iterable[OddsSnapshot]) -> list[list[Any]]:
    return [
        [
            snap.sportsbook_id,
            snap.status,
            iso(snap.last_updated),
            [[o.key, o.line, o.price_american] for o in snap.outcomes],
        ]
        for snap in snapshots
    ]


def offers(items: Iterable[PropOffer]) -> list[list[Any]]:
    return [
        [o.sportsbook_id, o.status, iso(o.last_updated), o.line, o.over_american, o.under_american]
        for o in items
    ]


def game_log(entries: Iterable[GameLogEntry], market: str) -> list[list[Any]]:
    """The player's games that have the market, in provider order."""
    return [
        [e.event_id, e.is_home, e.opponent_team_id, e.stats[market]]
        for e in entries
        if market in e.stats
    ]


def trend_log(entries: Iterable[GameLogEntry], market: str) -> list[list[Any]]:
    """:func:`game_log` with a fifth column, the game's ``overtime`` marker as given (None:
    not reported), for ``prop.trend_stress`` (F10). The same games in the same order, so
    columns 0 to 3 equal :func:`game_log`'s rows."""
    return [
        [e.event_id, e.is_home, e.opponent_team_id, e.stats[market], e.overtime]
        for e in entries
        if market in e.stats
    ]


def series(items: Sequence[LineSeries]) -> list[list[Any]]:
    return [
        [
            s.sportsbook_id,
            s.outcome_key,
            [[iso(p.timestamp), p.line, p.price_american] for p in s.points],
        ]
        for s in items
    ]


def event(item: Event) -> dict[str, Any]:
    return {
        "status": item.status,
        "score": [item.score.home, item.score.away] if item.score else None,
    }
