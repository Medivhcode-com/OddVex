"""Sync and settlement inbox routes (F02), behind the ``sync_inbox`` flag (404 while off)
and the ``sync_inbox`` entitlement (free; a visitor gets 401 while the flag is on)."""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import func, select

from ..db import SyncInboxResolution
from ..deps import CurrentUserDep, DbDep, NowDep, SettingsDep
from ..entitlements.service import require_entitlement
from ..errors import AUTH_ERROR_RESPONSES, NOT_FOUND_RESPONSE, RATE_LIMIT_RESPONSE, ErrorResponse
from ..flags.service import require_flag
from ..ratelimit import user_exclusive, user_rate_limit
from . import corrections, limits, service, snapshot
from .detect import detect
from .schemas import (
    EXCEPTION_ID_PATTERN,
    RESOLUTION_ID_PATTERN,
    InboxCountsOut,
    InboxKind,
    InboxOut,
    InboxResolutionOut,
    InboxResolutionPageOut,
)

router = APIRouter(
    prefix="/sync/inbox",
    tags=["sync-inbox"],
    responses=AUTH_ERROR_RESPONSES,
    # The flag first, so a visitor also gets 404 while it is off.
    dependencies=[Depends(require_flag("sync_inbox")), Depends(require_entitlement("sync_inbox"))],
)

_WRITE_LIMIT = Depends(user_rate_limit("writes"))
_DISABLED: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "The feature is switched off"}
}
_CONFLICT_ACTION: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorResponse,
        "description": (
            "`exception_changed` (it changed or was handled: reload), `cannot_correct` (the "
            "message says why), `inbox_history_full` or `inbox_restore_full`"
        ),
    }
}
ExceptionId = Annotated[str, Path(pattern=EXCEPTION_ID_PATTERN, max_length=48)]
ResolutionId = Annotated[str, Path(pattern=RESOLUTION_ID_PATTERN)]


@router.get(
    "",
    response_model=InboxOut,
    operation_id="get_sync_inbox",
    summary="Which dates your sync accounts imported, and what needs a look",
    description=(
        "Lists each sync account with the dates its imports brought in completely, and "
        "every open exception: dates not imported between two imported ranges (`gap`), a "
        "hand-entered bet that looks like an imported one (`duplicate`), and an imported "
        "bet the source graded differently from your OddVex record (`grading`). Each "
        "exception shows what the source and OddVex each recorded, as stored; nothing is "
        "calculated. Exceptions are worked out on every read and keep their id while "
        "nothing about them changes. `counts` ignores `kind`; `total` is what paging uses. "
        "`summary` says how many imported bets were compared for grading and why the others "
        "were not; show it when nothing is listed. One read per user at a time (429 with "
        "`Retry-After` while another runs)."
    ),
    responses={**_DISABLED, **RATE_LIMIT_RESPONSE},
)
def get_sync_inbox(
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    kind: Annotated[InboxKind | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=limits.INBOX_PAGE_MAX)] = 100,
    offset: Annotated[int, Query(ge=0, le=limits.INBOX_MAX_OFFSET)] = 0,
) -> InboxOut:
    # The read holds the whole ledger's snapshot while it runs: one at a time per user.
    with user_exclusive(request, "sync_inbox_read", user.id):
        snap = snapshot.load(db, user.id)
        found = detect(snap)
        counts = Counter(e.kind for e in found)
        selected = [e for e in found if kind is None or e.kind == kind]
        accounts = service.accounts(db, user.id, request.app.state.sync_registry, snap)
        standing, summary = service.comparison(snap, accounts)
        return InboxOut(
            accounts=accounts,
            imported_bets=standing.imported,
            compared_bets=standing.compared,
            source_open_bets=standing.source_open,
            awaiting_bets=standing.awaiting,
            kept_bets=standing.kept,
            kept_compared_bets=standing.kept_compared,
            summary=summary,
            counts=InboxCountsOut(
                gap=counts["gap"], duplicate=counts["duplicate"], grading=counts["grading"]
            ),
            total=len(selected),
            limit=limit,
            offset=offset,
            exceptions=service.render(db, user.id, selected[offset : offset + limit]),
        )


def _act(
    action: str,
    exception_id: str,
    user_id: str,
    db: DbDep,
    request: Request,
    now: NowDep,
    settings: SettingsDep,
) -> InboxResolutionOut:
    row = corrections.apply(
        db, user_id, exception_id, action, now=now, settings=settings, request=request
    )
    out = service.resolution_out(row)
    db.commit()
    return out


@router.post(
    "/exceptions/{exception_id}/correct",
    response_model=InboxResolutionOut,
    status_code=201,
    operation_id="correct_inbox_exception",
    summary="Correct your OddVex record as the source recorded it",
    description=(
        "The POST is the confirmation. A grading disagreement: your bet takes the source's "
        "result (and its amount, when it sent one), with the payout and profit worked out "
        "by the tracker's registered methods. A likely duplicate: the bet you entered by "
        "hand is removed and the imported one stays. Only your OddVex record changes; "
        "nothing is sent to a sportsbook. Audited, and undone by "
        "`POST /v1/sync/inbox/resolutions/{id}/revert`. Counts towards the per-user write "
        "limit."
    ),
    responses={**_DISABLED, **_CONFLICT_ACTION, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def correct_inbox_exception(
    exception_id: ExceptionId,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    now: NowDep,
    settings: SettingsDep,
) -> InboxResolutionOut:
    return _act("correct", exception_id, user.id, db, request, now, settings)


@router.post(
    "/exceptions/{exception_id}/dismiss",
    response_model=InboxResolutionOut,
    status_code=201,
    operation_id="dismiss_inbox_exception",
    summary="Keep your record as it is and hide this item",
    description=(
        "Nothing about your bets changes. A dismissed grading disagreement comes back if "
        "either side changes. Audited and can be undone. Counts towards the per-user write "
        "limit."
    ),
    responses={**_DISABLED, **_CONFLICT_ACTION, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def dismiss_inbox_exception(
    exception_id: ExceptionId,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    now: NowDep,
    settings: SettingsDep,
) -> InboxResolutionOut:
    return _act("dismiss", exception_id, user.id, db, request, now, settings)


@router.get(
    "/resolutions",
    response_model=InboxResolutionPageOut,
    operation_id="list_inbox_resolutions",
    summary="Your inbox history, newest first",
    responses=_DISABLED,
)
def list_inbox_resolutions(
    user: CurrentUserDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=limits.RESOLUTION_PAGE_MAX)] = 50,
    offset: Annotated[int, Query(ge=0, le=limits.MAX_OFFSET)] = 0,
) -> InboxResolutionPageOut:
    total = int(
        db.scalar(
            select(func.count())
            .select_from(SyncInboxResolution)
            .where(SyncInboxResolution.user_id == user.id)
        )
        or 0
    )
    rows = db.scalars(
        select(SyncInboxResolution)
        .where(SyncInboxResolution.user_id == user.id)
        .order_by(SyncInboxResolution.created_at.desc(), SyncInboxResolution.id)
        .limit(limit)
        .offset(offset)
    )
    return InboxResolutionPageOut(
        items=[service.resolution_out(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/resolutions/{resolution_id}/revert",
    response_model=InboxResolutionOut,
    operation_id="revert_inbox_resolution",
    summary="Undo a correction or a dismissal",
    description=(
        "Puts back exactly what the correction changed, or shows a dismissed item again. "
        "Refused with 409 `record_changed` when the bet has changed since the correction "
        "(edit it by hand instead), `already_reverted`, or `bet_limit_reached` when a "
        "removed bet cannot come back because the account is full. Counts towards the "
        "per-user write limit."
    ),
    responses={
        **NOT_FOUND_RESPONSE,
        409: {"model": ErrorResponse, "description": "Cannot be undone; the message says why"},
        **RATE_LIMIT_RESPONSE,
    },
    dependencies=[_WRITE_LIMIT],
)
def revert_inbox_resolution(
    resolution_id: ResolutionId,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    now: NowDep,
    settings: SettingsDep,
) -> InboxResolutionOut:
    restored: dict[str, int] = {}
    row = corrections.revert(
        db, user.id, resolution_id, now=now, settings=settings, request=request, restored=restored
    )
    out = service.resolution_out(row)
    # Bet tags (F15): present only when the removed bet had tags.
    out.tags_restored = restored.get("tags_restored")
    db.commit()
    return out
