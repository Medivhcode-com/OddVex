"""What an import records for the inbox, only while ``sync_inbox`` is on (F02).

``record()`` runs in ``run_sync`` after the import's rows are flushed:

1. **Coverage.** The provider's ``coverage`` goes on the run only when the run succeeded,
   left no bet out (none over the bet cap, none unstorable) and the range is valid. So a
   recorded range means "OddVex holds every bet the source had for these dates"; any
   other succeeded run records nothing, and the detector treats the days up to it as
   unknown (``snapshot.unchecked_until``).
2. **Source records.** For every fetched bet that OddVex holds from this connection (by
   user, provider, external id and connection: a bet held from another connection, or
   kept after a disconnect, is left alone), what the source said about it, checked as an
   import checks a bet (``sync.service._to_bet``). The first copy of an id in one fetch
   wins, as the import keeps the first. A bet whose values cannot be recorded loses its
   record: OddVex keeps no record rather than a stale one. Bets the source did not send
   keep their last one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..bets.storage import check_money_fits, stored_stake
from ..db import Bet, SyncConnection, SyncSourceRecord
from ..errors import ApiError
from ..quant import BET_RESULTS, LEG_RESULTS, QuantError, money
from ..sync.base import ExternalBet
from ..sync.service import ImportResult
from . import limits

_MAX_LEGS = 20


@dataclass(frozen=True, slots=True)
class SourceView:
    status: str
    result: str | None
    stake: Decimal
    payout: Decimal | None
    settled_at: datetime | None
    placed_at: datetime
    sportsbook: str
    first_selection: str
    leg_results: list[str | None]


def source_view(external: ExternalBet) -> SourceView | None:
    """The source's view of one bet, normalised as an import stores a bet, or None when a
    value cannot be recorded (the same rules as ``_to_bet``; a leg result ``pending`` is
    refused there too)."""
    try:
        if not external.external_bet_id or len(external.external_bet_id) > 120:
            return None
        settled = external.result is not None
        if settled and external.result not in BET_RESULTS:
            return None
        if external.placed_at.tzinfo is None:
            return None
        if settled and external.settled_at is not None and external.settled_at.tzinfo is None:
            return None
        if not 1 <= len(external.legs) <= _MAX_LEGS:
            return None
        results: list[str | None] = []
        for leg in external.legs:
            if leg.result is not None and (
                leg.result == "pending" or leg.result not in LEG_RESULTS
            ):
                return None
            results.append(leg.result)
        payout: Decimal | None = None
        if settled and external.payout is not None:
            check_money_fits(external.payout)
            if external.payout < 0:
                return None
            payout = money(external.payout)
        return SourceView(
            status="settled" if settled else "pending",
            result=external.result,
            stake=stored_stake(external.stake),
            payout=payout,
            settled_at=(
                external.settled_at.astimezone(UTC)
                if settled and external.settled_at is not None
                else None
            ),
            placed_at=external.placed_at.astimezone(UTC),
            sportsbook=external.sportsbook[:80],
            first_selection=external.legs[0].selection[:200],
            leg_results=results,
        )
    except (ApiError, QuantError, ArithmeticError, ValueError, OverflowError):
        return None


def _valid_coverage(coverage: object) -> tuple[date, date] | None:
    if not isinstance(coverage, tuple) or len(coverage) != 2:
        return None
    first, last = coverage
    if type(first) is not date or type(last) is not date or first > last:
        return None
    return first, last


def record(db: Session, connection: SyncConnection, result: ImportResult, now: datetime) -> None:
    run, fetch = result.run, result.fetch
    if fetch is None or run.status != "succeeded":
        return
    coverage = _valid_coverage(fetch.coverage)
    if coverage is not None and result.over_limit == 0 and result.rejected == 0:
        run.covered_from, run.covered_to = coverage

    first: dict[str, ExternalBet] = {}
    for external in fetch.bets:
        if external.external_bet_id:
            first.setdefault(external.external_bet_id, external)
    ids = list(first)
    for start in range(0, len(ids), limits.LOOKUP_CHUNK):
        chunk = ids[start : start + limits.LOOKUP_CHUNK]
        held: dict[str, str] = {
            external_id: bet_id
            for external_id, bet_id in db.execute(
                select(Bet.external_bet_id, Bet.id).where(
                    Bet.user_id == connection.user_id,
                    Bet.external_provider == connection.provider,
                    Bet.external_bet_id.in_(chunk),
                    Bet.sync_connection_id == connection.id,
                )
            )
            if external_id is not None
        }
        existing = {
            row.bet_id: row
            for row in db.scalars(
                select(SyncSourceRecord).where(SyncSourceRecord.bet_id.in_(list(held.values())))
            )
        }
        for external_id, bet_id in held.items():
            view = source_view(first[external_id])
            row = existing.get(bet_id)
            if view is None:
                if row is not None:
                    db.delete(row)
                continue
            if row is None:
                row = SyncSourceRecord(bet_id=bet_id, user_id=connection.user_id)
                db.add(row)
            row.connection_id = connection.id
            row.external_bet_id = external_id
            row.sportsbook = view.sportsbook
            row.placed_at = view.placed_at
            row.first_selection = view.first_selection
            row.status = view.status
            row.result = view.result
            row.stake = view.stake
            row.payout = view.payout
            row.settled_at = view.settled_at
            row.leg_results = view.leg_results
            row.run_id = run.id
            row.seen_at = now
