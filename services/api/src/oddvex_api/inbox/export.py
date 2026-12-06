"""The sync inbox's part of the account export (F02).

Two members, streamed in batches by ``account/export.py`` like the other growing parts
when the account has at least one row for them (two ``EXISTS`` queries), and null
otherwise, as every optional member of the document is.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from ..db import SyncInboxResolution, SyncSourceRecord
from .keys import money_text
from .schemas import ExportInboxResolutionOut, ExportSourceRecordOut

#: Rows read and written per batch, as the account export's ``BET_BATCH``. A resolution is
#: at most about 60 KB (measured: ``restore`` of a removed 20-leg bet with every text column
#: full of 4-byte characters, 51 KB, plus ``shown`` and ``change``, 8 KB), so a batch is at
#: most about 3 MB in that worst case; a source record is under 2 KB.
BATCH = 50


def _resolution_json(row: SyncInboxResolution) -> str:
    return ExportInboxResolutionOut(
        id=row.id,
        exception_id=row.exception_id,
        kind=row.kind,
        action=row.action,
        bet_id=row.bet_id,
        other_bet_id=row.other_bet_id,
        connection_id=row.connection_id,
        shown=row.shown,
        change=row.change,
        restore=json.loads(row.restore) if row.restore else None,
        created_at=row.created_at,
        reverted_at=row.reverted_at,
    ).model_dump_json()


def _record_json(row: SyncSourceRecord) -> str:
    return ExportSourceRecordOut(
        bet_id=row.bet_id,
        connection_id=row.connection_id,
        external_bet_id=row.external_bet_id,
        sportsbook=row.sportsbook,
        placed_at=row.placed_at,
        first_selection=row.first_selection,
        status=row.status,
        result=row.result,
        stake=money_text(row.stake),
        payout=money_text(row.payout) if row.payout is not None else None,
        settled_at=row.settled_at,
        leg_results=list(row.leg_results),
        run_id=row.run_id,
        seen_at=row.seen_at,
    ).model_dump_json()


#: document key -> (model, paging time, paging id, row to JSON), in document order.
STREAMED: dict[str, tuple[Any, Any, Any, Callable[[Any], str]]] = {
    "sync_inbox_resolutions": (
        SyncInboxResolution,
        SyncInboxResolution.created_at,
        SyncInboxResolution.id,
        _resolution_json,
    ),
    "sync_source_records": (
        SyncSourceRecord,
        SyncSourceRecord.seen_at,
        SyncSourceRecord.bet_id,
        _record_json,
    ),
}


def present(session: Session, user_id: str) -> list[str]:
    """The members this account's export carries, in document order."""
    return [
        key
        for key, (model, *_rest) in STREAMED.items()
        if session.scalar(select(exists().where(model.user_id == user_id)))
    ]
