"""What the detector reads, loaded in one go per request (F02).

Only the columns detection needs: the user's bets without their text, the source's view
of each synced bet, the date ranges each connection's imports covered, and the active
dismissals. Each leg's identity (:class:`LegKey`) is loaded only for bets that could be a
duplicate, and kept small: short codes are shared, an event id or label is kept as an
8-byte digest of its folded text. Display details (selections, labels) are loaded later,
for the exceptions on the page only.
"""

from __future__ import annotations

import hashlib
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import (
    Bet,
    BetLeg,
    SyncConnection,
    SyncImportRun,
    SyncInboxResolution,
    SyncSourceRecord,
)
from ..textnorm import fold
from . import limits
from .keys import money_text, odds_text

Interval = tuple[date, date]


@dataclass(frozen=True, slots=True)
class BetRow:
    id: str
    source: str
    connection_id: str | None
    sportsbook_key: str
    stake: Decimal
    odds_decimal: Decimal
    placed_at: datetime
    status: str
    result: str | None
    payout: Decimal | None
    leg_count: int


class LegKey(NamedTuple):
    """What identifies one leg for the duplicate rule. Each part is ``""`` when the leg
    has none, so "both have one" is two truth tests. ``market``, ``league``, ``line`` and
    ``outcome`` are folded text; ``event_id`` and ``event`` are digests (:func:`digest`)
    of the folded event id and event label."""

    market: str
    league: str = ""
    event_id: bytes = b""
    event: bytes = b""
    line: str = ""
    outcome: str = ""


def digest(text: str | None) -> bytes:
    """An 8-byte BLAKE2b digest of ``fold(text)``, or ``b""`` when there is no text. Two
    different texts share a digest with a chance of about 1 in 2**64 per pair."""
    folded = fold(text)
    return hashlib.blake2b(folded.encode(), digest_size=8).digest() if folded else b""


@dataclass(frozen=True, slots=True)
class SourceRow:
    """What the source last said about one synced bet (``sync_source_records``)."""

    bet_id: str
    status: str
    result: str | None
    stake: Decimal
    payout: Decimal | None
    seen_at: datetime


@dataclass(frozen=True, slots=True)
class ConnectionRow:
    id: str
    #: Merged, sorted, at most ``MAX_COVERAGE_INTERVALS`` (the latest).
    intervals: tuple[Interval, ...]
    #: The last date an import with no recorded dates could have covered, or None.
    unchecked_until: date | None
    created_at: datetime | None = None
    #: How many merged ranges there are in all (``intervals`` may hold fewer).
    coverage_total: int = 0


@dataclass(frozen=True, slots=True)
class LedgerSnapshot:
    bets: tuple[BetRow, ...]
    #: bet id -> its legs' identities, sorted (only bets that could be duplicates).
    legs: dict[str, tuple[LegKey, ...]]
    sources: dict[str, SourceRow]
    connections: tuple[ConnectionRow, ...]
    dismissed: frozenset[str] = field(default_factory=frozenset)


def merge(intervals: list[Interval] | tuple[Interval, ...]) -> list[Interval]:
    """Sorted, merged ranges: two join when the second starts at most a day after the
    first ends."""
    merged: list[Interval] = []
    for first, last in sorted(intervals):
        if merged and first <= merged[-1][1] + timedelta(days=1):
            if last > merged[-1][1]:
                merged[-1] = (merged[-1][0], last)
        else:
            merged.append((first, last))
    return merged


def _coverage(db: Session, connection_id: str) -> tuple[tuple[Interval, ...], int]:
    """The connection's covered ranges, merged while they stream in date order. Memory
    grows with the merged ranges kept (at most ``MAX_COVERAGE_INTERVALS``), not with the
    runs."""
    kept: deque[Interval] = deque(maxlen=limits.MAX_COVERAGE_INTERVALS)
    total = 0
    current: Interval | None = None
    rows = db.execute(
        select(SyncImportRun.covered_from, SyncImportRun.covered_to)
        .where(
            SyncImportRun.connection_id == connection_id,
            SyncImportRun.covered_from.is_not(None),
            SyncImportRun.covered_to.is_not(None),
        )
        .order_by(SyncImportRun.covered_from, SyncImportRun.covered_to)
        .execution_options(yield_per=1000)
    )
    for first, last in rows:
        if current is not None and first <= current[1] + timedelta(days=1):
            current = (current[0], max(current[1], last))
            continue
        if current is not None:
            kept.append(current)
            total += 1
        current = (first, last)
    if current is not None:
        kept.append(current)
        total += 1
    return tuple(kept), total


def unchecked_until(db: Session, connection_ids: list[str]) -> dict[str, date]:
    """Per connection: the day after the latest succeeded import that recorded no dates.

    Such an import (made while the flag was off, from a provider that does not say, or
    one that left bets out) may have brought in any day up to the day it ran, so no hole
    up to then can be shown to be a gap. The day after allows for a run that crosses
    midnight. Read from ``started_at``, the request's clock, so the answer is the same
    every time it is computed.
    """
    if not connection_ids:
        return {}
    rows = db.execute(
        select(SyncImportRun.connection_id, func.max(SyncImportRun.started_at))
        .where(
            SyncImportRun.connection_id.in_(connection_ids),
            SyncImportRun.status == "succeeded",
            SyncImportRun.covered_from.is_(None),
        )
        .group_by(SyncImportRun.connection_id)
    )
    found: dict[str, date] = {}
    for connection_id, latest in rows:
        if latest is None:
            continue
        when = latest if isinstance(latest, datetime) else datetime.fromisoformat(str(latest))
        found[connection_id] = when.date() + timedelta(days=1)
    return found


def load(db: Session, user_id: str) -> LedgerSnapshot:
    leg_counts: dict[str, int] = {
        bet_id: int(count)
        for bet_id, count in db.execute(
            select(BetLeg.bet_id, func.count())
            .join(Bet, Bet.id == BetLeg.bet_id)
            .where(Bet.user_id == user_id)
            .group_by(BetLeg.bet_id)
        )
    }
    bets = tuple(
        BetRow(
            id=row.id,
            source=row.source,
            connection_id=row.sync_connection_id,
            sportsbook_key=row.sportsbook_key or fold(row.sportsbook),
            stake=row.stake,
            odds_decimal=row.odds_decimal,
            placed_at=row.placed_at,
            status=row.status,
            result=row.result,
            payout=row.payout,
            leg_count=int(leg_counts.get(row.id, 0)),
        )
        for row in db.execute(
            select(
                Bet.id,
                Bet.source,
                Bet.sync_connection_id,
                Bet.sportsbook_key,
                Bet.sportsbook,
                Bet.stake,
                Bet.odds_decimal,
                Bet.placed_at,
                Bet.status,
                Bet.result,
                Bet.payout,
            ).where(Bet.user_id == user_id)
        )
    )

    # Leg identities only for bets in a group that holds both a synced and a hand-entered bet.
    groups: dict[tuple[str, str, str, int], set[str]] = {}
    for bet in bets:
        key = (
            bet.sportsbook_key,
            money_text(bet.stake),
            odds_text(bet.odds_decimal),
            bet.leg_count,
        )
        groups.setdefault(key, set()).add(bet.source)
    by_id = {bet.id: bet for bet in bets}
    candidates = [
        bet.id
        for bet in bets
        if groups[
            (bet.sportsbook_key, money_text(bet.stake), odds_text(bet.odds_decimal), bet.leg_count)
        ]
        >= {"sync", "manual"}
    ]
    # One shared object per distinct short code, so a code repeated on many legs is held once.
    shared: dict[str, str] = {}

    def code(text: str) -> str:
        return shared.setdefault(text, text)

    collected: dict[str, list[LegKey]] = {}
    for start in range(0, len(candidates), limits.LOOKUP_CHUNK):
        chunk = candidates[start : start + limits.LOOKUP_CHUNK]
        for leg in db.execute(
            select(
                BetLeg.bet_id,
                BetLeg.market,
                BetLeg.league,
                BetLeg.event_id,
                BetLeg.event_label,
                BetLeg.line,
                BetLeg.outcome_key,
            ).where(BetLeg.bet_id.in_(chunk))
        ):
            collected.setdefault(leg.bet_id, []).append(
                LegKey(
                    market=code(fold(leg.market)),
                    league=code(fold(leg.league)),
                    event_id=digest(leg.event_id),
                    event=digest(leg.event_label),
                    line=code(money_text(leg.line)),
                    outcome=code(fold(leg.outcome_key)),
                )
            )
    legs = {bet_id: tuple(sorted(found)) for bet_id, found in collected.items() if bet_id in by_id}

    sources = {
        row.bet_id: SourceRow(
            bet_id=row.bet_id,
            status=row.status,
            result=row.result,
            stake=row.stake,
            payout=row.payout,
            seen_at=row.seen_at,
        )
        for row in db.execute(
            select(
                SyncSourceRecord.bet_id,
                SyncSourceRecord.status,
                SyncSourceRecord.result,
                SyncSourceRecord.stake,
                SyncSourceRecord.payout,
                SyncSourceRecord.seen_at,
            ).where(SyncSourceRecord.user_id == user_id)
        )
    }

    connection_rows = db.execute(
        select(SyncConnection.id, SyncConnection.created_at)
        .where(SyncConnection.user_id == user_id)
        .order_by(SyncConnection.created_at, SyncConnection.id)
    ).all()
    unchecked = unchecked_until(db, [row.id for row in connection_rows])
    connections = []
    for row in connection_rows:
        intervals, total = _coverage(db, row.id)
        connections.append(
            ConnectionRow(
                id=row.id,
                intervals=intervals,
                unchecked_until=unchecked.get(row.id),
                created_at=row.created_at,
                coverage_total=total,
            )
        )

    dismissed = frozenset(
        db.scalars(
            select(SyncInboxResolution.exception_id).where(
                SyncInboxResolution.user_id == user_id,
                SyncInboxResolution.action == "dismiss",
                SyncInboxResolution.reverted_at.is_(None),
            )
        )
    )
    return LedgerSnapshot(
        bets=bets,
        legs=legs,
        sources=sources,
        connections=tuple(connections),
        dismissed=dismissed,
    )
