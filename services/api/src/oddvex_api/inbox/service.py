"""Reading the inbox (F02): the accounts, the exceptions as the API shows them, and the
interface later items use.

For later items (F03 Leak Report, F04 Today, F35 Evidence packs)::

    from oddvex_api.inbox import service as inbox
    for exception in inbox.open_exceptions(db, user_id):
        exception.kind, exception.bet_ids, exception.dates, exception.connection_id

``open_exceptions`` is exactly what ``GET /v1/sync/inbox`` lists (unpaged, without
dismissed items). Resolutions are rows of ``sync_inbox_resolutions`` and audit entries
``inbox.correct``, ``inbox.dismiss`` and ``inbox.revert``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Bet, SyncConnection, SyncImportRun, SyncInboxResolution, SyncSourceRecord
from ..sync import service as sync_service
from ..sync.registry import SyncRegistry
from . import limits, snapshot
from .detect import ACTIONS, DISMISS_TEXTS, TITLES, InboxException, detect
from .schemas import (
    DateRangeOut,
    InboxAccountOut,
    InboxBetOut,
    InboxChangeOut,
    InboxExceptionOut,
    InboxResolutionOut,
    InboxShownOut,
    InboxSideOut,
)

DISCONNECTED = "Disconnected account"


def open_exceptions(db: Session, user_id: str) -> list[InboxException]:
    """Every open exception of the user, in the inbox's order."""
    return detect(snapshot.load(db, user_id))


def bet_out(bet: Bet) -> InboxBetOut:
    """An OddVex bet as the inbox shows it: stored values, nothing calculated."""
    return InboxBetOut(
        bet_id=bet.id,
        external_bet_id=bet.external_bet_id,
        origin="sync" if bet.source == "sync" else "manual",
        sportsbook=bet.sportsbook,
        placed_at=bet.placed_at,
        settled_at=bet.settled_at,
        status=bet.status,  # type: ignore[arg-type]
        result=bet.result,
        settled_by=bet.settled_by,
        stake=float(bet.stake),
        payout=float(bet.payout) if bet.payout is not None else None,
        profit=float(bet.profit) if bet.profit is not None else None,
        leg_count=len(bet.legs),
        first_selection=bet.legs[0].selection if bet.legs else "",
    )


def source_out(record: SyncSourceRecord) -> InboxBetOut:
    """What the source sent, from the stored record only: no OddVex value, no profit."""
    return InboxBetOut(
        bet_id=None,
        external_bet_id=record.external_bet_id,
        origin="source",
        sportsbook=record.sportsbook,
        placed_at=record.placed_at,
        settled_at=record.settled_at,
        status=record.status,  # type: ignore[arg-type]
        result=record.result,
        settled_by=None,
        stake=float(record.stake),
        payout=float(record.payout) if record.payout is not None else None,
        profit=None,
        leg_count=len(record.leg_results),
        first_selection=record.first_selection,
    )


def _chunks(ids: Iterable[str]) -> Iterable[list[str]]:
    items = sorted(set(ids))
    for start in range(0, len(items), limits.LOOKUP_CHUNK):
        yield items[start : start + limits.LOOKUP_CHUNK]


def labels(db: Session, user_id: str) -> dict[str, str]:
    rows = db.execute(
        select(SyncConnection.id, SyncConnection.label).where(SyncConnection.user_id == user_id)
    )
    return {str(row[0]): str(row[1]) for row in rows}


def render(
    db: Session, user_id: str, found: list[InboxException], names: dict[str, str] | None = None
) -> list[InboxExceptionOut]:
    """The exceptions as the API shows them. Loads only the bets and source records these
    exceptions name (a page holds at most 200 exceptions, so at most 400 bets)."""
    names = labels(db, user_id) if names is None else names
    bets: dict[str, Bet] = {}
    for chunk in _chunks(i for e in found for i in e.bet_ids):
        for bet in db.scalars(select(Bet).where(Bet.user_id == user_id, Bet.id.in_(chunk))):
            bets[bet.id] = bet
    records: dict[str, SyncSourceRecord] = {}
    for chunk in _chunks(e.source_bet_id for e in found if e.source_bet_id):
        for row in db.scalars(
            select(SyncSourceRecord).where(
                SyncSourceRecord.user_id == user_id, SyncSourceRecord.bet_id.in_(chunk)
            )
        ):
            records[row.bet_id] = row
    out: list[InboxExceptionOut] = []
    for e in found:
        record: SyncSourceRecord | None = records.get(e.source_bet_id) if e.source_bet_id else None
        out.append(
            InboxExceptionOut(
                id=e.id,
                kind=e.kind,  # type: ignore[arg-type]
                title=TITLES[e.kind],
                connection_id=e.connection_id,
                connection_label=(
                    names.get(e.connection_id, DISCONNECTED) if e.connection_id else DISCONNECTED
                ),
                dates=DateRangeOut(from_date=e.dates[0], to_date=e.dates[1]) if e.dates else None,
                source=InboxSideOut(
                    summary=e.source_summary,
                    as_of=e.as_of,
                    bets=[source_out(record)] if record is not None else [],
                ),
                oddvex=InboxSideOut(
                    summary=e.oddvex_summary,
                    bets=[bet_out(bets[i]) for i in e.bet_ids if i in bets],
                ),
                actions=list(ACTIONS[e.kind]),  # type: ignore[arg-type]
                correction_text=e.correction_text,
                dismiss_text=DISMISS_TEXTS[e.kind],
            )
        )
    return out


def shown(db: Session, user_id: str, exception: InboxException) -> InboxShownOut:
    (out,) = render(db, user_id, [exception])
    return InboxShownOut(title=out.title, source=out.source, oddvex=out.oddvex)


def _long_date(value: date) -> str:
    return f"{value:%B} {value.day}, {value.year}"


def accounts(
    db: Session, user_id: str, registry: SyncRegistry, snap: snapshot.LedgerSnapshot
) -> list[InboxAccountOut]:
    """Which accounts imported which dates: one row per connection."""
    connections = list(
        db.scalars(
            select(SyncConnection)
            .where(SyncConnection.user_id == user_id)
            .order_by(SyncConnection.created_at, SyncConnection.id)
        )
    )
    if not connections:
        return []
    tallies: dict[tuple[str, str], int] = {
        (connection_id, status): int(count)
        for connection_id, status, count in db.execute(
            select(SyncImportRun.connection_id, SyncImportRun.status, func.count())
            .where(SyncImportRun.connection_id.in_([c.id for c in connections]))
            .group_by(SyncImportRun.connection_id, SyncImportRun.status)
        )
    }
    coverage = {c.id: c for c in snap.connections}
    standing: dict[str, Standing] = {}
    for bet in snap.bets:
        if bet.source == "sync" and bet.connection_id is not None:
            standing.setdefault(bet.connection_id, Standing()).add(standing_of(bet, snap))
    out: list[InboxAccountOut] = []
    for connection in connections:
        base = sync_service.connection_out(db, connection, registry.get(connection.provider))
        row = coverage.get(connection.id)
        intervals = row.intervals if row else ()
        unchecked = row.unchecked_until if row else None
        merged = snapshot.merge(intervals)
        # An unrecorded import hides a gap only if some day between two ranges falls on or
        # before ``unchecked_until``; every such day is after the first range ends.
        hides = unchecked is not None and len(merged) > 1 and unchecked > merged[0][1]
        if not intervals:
            state, note = (
                "none",
                "No import from this account recorded which dates it brought in, so gaps "
                "cannot be checked.",
            )
        elif hides and unchecked is not None:
            state, note = (
                "partial",
                f"Gaps up to {_long_date(unchecked)} cannot be checked: an import made by "
                "then did not record its dates (the inbox was off, the account did not say, "
                "or bets were left out).",
            )
        elif unchecked is not None:
            unchecked = None
            state, note = (
                "checked",
                "Every gap between the dates below can be checked: the imports that did not "
                "record their dates ran before any gap could start.",
            )
        else:
            state, note = "checked", "Every import from this account recorded its dates."
        shown_ranges = list(reversed(intervals))[: limits.SHOWN_COVERAGE_INTERVALS]
        out.append(
            InboxAccountOut(
                connection_id=connection.id,
                label=connection.label,
                provider_name=base.provider_name,
                is_mock=base.is_mock,
                last_synced_at=connection.last_synced_at,
                bet_count=base.bet_count,
                compared_bets=standing.get(connection.id, Standing()).compared,
                source_open_bets=standing.get(connection.id, Standing()).source_open,
                comparison_note=account_note(standing.get(connection.id, Standing())),
                imports_succeeded=tallies.get((connection.id, "succeeded"), 0),
                imports_failed=tallies.get((connection.id, "failed"), 0),
                coverage_state=state,  # type: ignore[arg-type]
                unchecked_until=unchecked,
                coverage=[DateRangeOut(from_date=a, to_date=b) for a, b in shown_ranges],
                coverage_total=row.coverage_total if row else 0,
                coverage_note=note,
                last_run=base.last_run,
            )
        )
    return out


def _bets(count: int) -> str:
    return "1 imported bet" if count == 1 else f"{count} imported bets"


#: Where an imported bet stands for the grading comparison (:func:`standing_of`).
COMPARED = "compared"
SOURCE_OPEN = "source_open"
AWAITING = "awaiting"
KEPT = "kept"
KEPT_COMPARED = "kept_compared"


def standing_of(bet: snapshot.BetRow, snap: snapshot.LedgerSnapshot) -> str:
    """Where one imported bet stands, by the grading rule (``detect.detect_grading``):
    only a bet whose stored source record is settled is compared.

    * ``compared`` / ``kept_compared``: the source record is settled, so the grading is
      compared. ``kept_compared`` is a bet kept after its account was disconnected: it is
      compared with the last copy the source sent, which no import can update.
    * ``source_open``: the source record still shows the bet open, so there is no result to
      compare yet; a later import from its account can bring one.
    * ``awaiting``: no source record (imported while the inbox was off, or its values could
      not be recorded); a later import from its account that brings it in records one.
    * ``kept``: kept after its account was disconnected and not compared. An import records
      only bets linked to the importing account (``capture.record``), and a reconnected
      account's import does not relink a bet it already holds, so no import can bring a
      record (or a result) for it.
    """
    source = snap.sources.get(bet.id)
    settled = source is not None and source.status == "settled"
    if bet.connection_id is None:
        return KEPT_COMPARED if settled else KEPT
    if settled:
        return COMPARED
    return SOURCE_OPEN if source is not None else AWAITING


@dataclass(slots=True)
class Standing:
    """How many imported bets stand where (:func:`standing_of`)."""

    imported: int = 0
    compared: int = 0
    source_open: int = 0
    awaiting: int = 0
    kept: int = 0
    kept_compared: int = 0

    def add(self, where: str) -> None:
        self.imported += 1
        if where in (COMPARED, KEPT_COMPARED):
            self.compared += 1
        if where == SOURCE_OPEN:
            self.source_open += 1
        elif where == AWAITING:
            self.awaiting += 1
        elif where == KEPT:
            self.kept += 1
        elif where == KEPT_COMPARED:
            self.kept_compared += 1


def standing(snap: snapshot.LedgerSnapshot) -> Standing:
    out = Standing()
    for bet in snap.bets:
        if bet.source == "sync":
            out.add(standing_of(bet, snap))
    return out


def _who(count: int, imported: int) -> tuple[str, bool]:
    """The subject for ``count`` of ``imported`` bets, and whether it is plural."""
    if imported == 1:
        return "It", False
    if count == imported:
        return f"All {count} of them", True
    return f"{count} of them", count != 1


def _reasons(counts: Standing, own_account: bool) -> list[str]:
    """One sentence per reason some imported bets were not compared, and one for the
    compared bets whose copy can no longer be updated. Says only what the rule did and
    promises a later comparison only where an import can bring one."""
    account = "this account" if own_account else "{its} account"
    out: list[str] = []
    if counts.source_open:
        who, many = _who(counts.source_open, counts.imported)
        out.append(
            f"{who} {'are' if many else 'is'} still open at the source, so there is no "
            f"result to compare yet; {'they are' if many else 'it is'} compared if an "
            f"import from {account.format(its='their' if many else 'its')} brings the "
            "source's result."
        )
    if counts.awaiting:
        who, many = _who(counts.awaiting, counts.imported)
        out.append(
            "OddVex holds no copy of what the source sent for "
            f"{who[0].lower() + who[1:]} (for example, bets imported while the "
            "inbox was off); "
            f"{'they are' if many else 'it is'} compared if an import from "
            f"{account.format(its='their' if many else 'its')} brings "
            f"{'them' if many else 'it'} in again."
        )
    if counts.kept:
        who, many = _who(counts.kept, counts.imported)
        out.append(
            f"{who} {'were' if many else 'was'} kept when {'their' if many else 'its'} "
            "account was disconnected, so no import can bring what the source sent for "
            f"{'them' if many else 'it'}, and {'they are' if many else 'it is'} not compared."
        )
    if counts.kept_compared:
        who, many = _who(counts.kept_compared, counts.imported)
        out.append(
            f"{who} {'were' if many else 'was'} kept when {'their' if many else 'its'} "
            f"account was disconnected: {'they are' if many else 'it is'} compared with the "
            "last copy the source sent, which no import can update."
        )
    return out


def account_note(counts: Standing) -> str:
    """One account's imported bets, as compared: plain sentences, nothing calculated."""
    if counts.imported == 0:
        return "OddVex holds no bets imported from this account."
    lead = (
        f"{_bets(counts.imported)} from this account, {counts.compared} compared with what "
        "the source sent."
    )
    return " ".join([lead, *_reasons(counts, own_account=True)])


def comparison(
    snap: snapshot.LedgerSnapshot, account_rows: list[InboxAccountOut]
) -> tuple[Standing, str]:
    """Where the user's imported bets stand (:func:`standing_of`), and plain sentences
    saying how many were compared for grading and why the others were not, and whether
    some dates could not be checked for gaps. Clients show it when nothing is listed, so
    it never says more than was compared, and promises a later comparison only where an
    import can bring one."""
    counts = standing(snap)
    imported, compared = counts.imported, counts.compared
    if imported == 0:
        text = "OddVex holds no imported bets, so there was nothing to compare."
    else:
        if compared == imported:
            whole = f"your {_bets(imported)}" if imported == 1 else f"all {_bets(imported)}"
        elif compared == 0:
            whole = f"none of your {_bets(imported)}"
        else:
            whole = f"{compared} of your {_bets(imported)}"
        text = " ".join(
            [
                f"The inbox compared {whole} with what the source sent.",
                *_reasons(counts, own_account=False),
            ]
        )
    if any(account.coverage_state != "checked" for account in account_rows):
        text += " Some dates could not be checked for gaps; each account says which."
    return counts, text.strip()


def resolution_out(row: SyncInboxResolution) -> InboxResolutionOut:
    return InboxResolutionOut(
        id=row.id,
        exception_id=row.exception_id,
        kind=row.kind,  # type: ignore[arg-type]
        action=row.action,  # type: ignore[arg-type]
        bet_id=row.bet_id,
        other_bet_id=row.other_bet_id,
        connection_id=row.connection_id,
        shown=InboxShownOut.model_validate(row.shown),
        change=InboxChangeOut.model_validate(row.change) if row.change else None,
        created_at=row.created_at,
        reverted_at=row.reverted_at,
        can_revert=row.reverted_at is None,
    )
