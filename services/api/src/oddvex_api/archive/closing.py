"""When a game closed in the archive, and its legs read at that moment (F03, additive).

The close of a game is its last ``upcoming`` capture: the retention prune keeps that
capture (the "closing capture") and the game's last one for 400 days, and keeps every
capture run, so :func:`closing_moment` answers the same before and after the prune.
It answers ``closed`` only when that capture shows the game before its start and no
more than ``snapshot_max_gap_seconds`` before it; a game that may still be ahead is
``not_closed``; a game that left the feed without being seen in play is
``start_not_seen``; a game still captured ``upcoming`` after its start time is
``start_time_passed_upcoming`` (its last pregame capture cannot be told apart from an
in-play one); anything else is ``close_not_captured`` or ``not_captured``. It never takes
an in-play quote, or a quote from long before the start, as the close.

:func:`latest_capture_at` tells whether a read as of a moment is final: a capture taken
after it is in the archive.

:func:`close_reads` reads each game's legs from the archive as of its closing capture,
through P0.1's placement join (``placement.leg_reads_once``), and makes the whole read
again when a prune started while it was being made (``view.prune_marker``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import ArchivedEvent, BetLeg, SnapshotRun
from ..providers import SportsDataProvider
from .placement import LegRead, leg_reads_once
from .view import READ_ATTEMPTS, ArchiveBusy, ArchiveView, prune_marker

ClosingStatus = Literal[
    "closed",
    "not_closed",
    "start_not_seen",
    "start_time_passed_upcoming",
    "close_not_captured",
    "not_captured",
]


@dataclass(frozen=True, slots=True)
class Closing:
    status: ClosingStatus
    #: The closing capture's time, only when ``closed``.
    at: datetime | None = None


def _latest_row(
    session: Session, provider_name: str, event_id: str, status: str | None = None
) -> ArchivedEvent | None:
    query = select(ArchivedEvent).where(
        ArchivedEvent.provider == provider_name, ArchivedEvent.event_id == event_id
    )
    if status is not None:
        query = query.where(ArchivedEvent.status == status)
    return session.scalars(query.order_by(ArchivedEvent.captured_at.desc()).limit(1)).first()


def _odds_run_after(session: Session, provider_name: str, moment: datetime) -> bool:
    found = session.scalar(
        select(SnapshotRun.id)
        .where(
            SnapshotRun.kind == "odds",
            SnapshotRun.provider == provider_name,
            SnapshotRun.status == "ok",
            SnapshotRun.captured_at > moment,
        )
        .limit(1)
    )
    return found is not None


def latest_capture_at(session: Session, provider_name: str) -> datetime | None:
    """When the latest odds capture in the archive was taken (any status), or None.

    A read as of a moment is final once this is later than the moment. Only odds captures
    write event and odds rows; on PostgreSQL capture passes never overlap
    (``capture.ADVISORY_LOCK_KEY``) and each stamps its runs with the provider's clock when
    it starts. So once a capture taken after the moment is committed, no row captured at
    or before the moment can still arrive. Before that, a capture already running, or the
    next one, may still be taken at or before it, and change what the read gives. One
    statement."""
    found: datetime | None = session.scalar(
        select(func.max(SnapshotRun.captured_at)).where(
            SnapshotRun.kind == "odds", SnapshotRun.provider == provider_name
        )
    )
    return found


def closing_moment(
    session: Session, provider_name: str, event_id: str, settings: Settings
) -> Closing:
    """The game's close in the archive. Three statements; in this order:

    ===============================================================  ======================
    no event row for the game                                        ``not_captured``
    its latest row is ``upcoming`` and no ``ok`` odds capture ran     ``not_closed``
    after that row's start time (the game may still be ahead)
    its latest row is ``upcoming``, captured at or before the start   ``start_not_seen``
    time, and an ``ok`` odds capture ran after the start: the game
    left the feed without being seen in play (postponed, cancelled,
    or not captured live), so no close is claimed
    the last ``upcoming`` row (the latest row or not) was captured    ``start_time_passed_upcoming``
    after the start time: the status lagged past the start, so which
    capture was the last before it cannot be confirmed
    no ``upcoming`` row (first captured in play)                     ``close_not_captured``
    the last ``upcoming`` row was captured more than                 ``close_not_captured``
    ``snapshot_max_gap_seconds`` before the start time
    otherwise                                                        ``closed``, at its time
    ===============================================================  ======================

    So ``closed`` needs a capture of the game in play after its last ``upcoming`` one
    (final games are not captured, and the prune keeps a game's last capture).
    """
    latest = _latest_row(session, provider_name, event_id)
    if latest is None:
        return Closing("not_captured")
    if latest.status == "upcoming":
        if not _odds_run_after(session, provider_name, latest.start_time):
            return Closing("not_closed")
        if latest.captured_at <= latest.start_time:
            return Closing("start_not_seen")
        return Closing("start_time_passed_upcoming")
    closing = _latest_row(session, provider_name, event_id, "upcoming")
    if closing is None:
        return Closing("close_not_captured")
    if closing.captured_at > closing.start_time:
        return Closing("start_time_passed_upcoming")
    if closing.start_time - closing.captured_at > timedelta(
        seconds=settings.snapshot_max_gap_seconds
    ):
        return Closing("close_not_captured")
    return Closing("closed", closing.captured_at)


@dataclass(frozen=True, slots=True)
class CloseRead:
    closing: Closing
    #: Leg id -> the leg read as of the closing capture; empty unless ``closed``.
    legs: dict[str, LegRead]


def close_reads(
    session: Session,
    provider: SportsDataProvider,
    settings: Settings,
    legs_by_event: Mapping[str, Sequence[BetLeg]],
    book_ids: Sequence[str],
    sportsbooks: Sequence[Sequence[str]],
) -> dict[str, CloseRead]:
    """Each game's close and its legs read then. For one game: the prune marker, the
    closing moment, then (when closed) every leg of the game on one view as of the
    closing capture; the answer is kept only if no prune started meanwhile and every
    capture read is still held, else the game is read again, :data:`READ_ATTEMPTS` times
    at most (then :class:`ArchiveBusy`)."""
    found: dict[str, CloseRead] = {}
    for event_id, legs in legs_by_event.items():
        for _ in range(READ_ATTEMPTS):
            marker = prune_marker(session)
            closing = closing_moment(session, provider.name, event_id, settings)
            reads: dict[str, LegRead] = {}
            settled = True
            if closing.status == "closed" and closing.at is not None:
                view = ArchiveView(session, provider, closing.at, settings)
                for leg, read in zip(
                    legs, leg_reads_once(view, legs, book_ids, sportsbooks), strict=True
                ):
                    reads[leg.id] = read
                settled = view.settled()
            if settled and prune_marker(session) == marker:
                found[event_id] = CloseRead(closing, reads)
                break
        else:
            raise ArchiveBusy("the prune kept changing the rows this read needs")
    return found


__all__ = [
    "CloseRead",
    "Closing",
    "ClosingStatus",
    "close_reads",
    "closing_moment",
    "latest_capture_at",
]
