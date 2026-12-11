"""The three public routes of the open scorecards (F12).

Each route is declared with, in this order, the ``open_scorecards`` flag (404
``feature_disabled`` while it is off, after one flag read and nothing else), the per-address
rate limit (bucket ``scorecards``) and the free entitlement ``scorecards`` (open to
visitors: :func:`require_open_entitlement`). The series and records routes are P0.6
surfaces (``suppression.registry.SURFACES``): a viewer in Quiet Mode gets no figures and no
records. Only series of the running provider are served.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, Path, Query, Request

from ..deps import DbDep, ProviderDep, ViewerDep
from ..entitlements.service import require_open_entitlement
from ..errors import ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ApiError, ErrorResponse
from ..flags.service import require_flag
from ..provenance.deps import ProvBuildDep, checked
from ..ratelimit import rate_limit
from ..suppression.verdict import Verdict
from . import service
from . import signals as rules
from .schemas import ScorecardIndexOut, ScorecardRecordPageOut, ScorecardSeriesOut, SignalKey

router = APIRouter(tags=["scorecards"])

#: How long a series request waits for a summary slot before 429 ``scorecards_busy``.
SUMMARY_WAIT_SECONDS = 1.0

_DEPENDENCIES = [
    Depends(require_flag(rules.FLAG)),
    Depends(rate_limit("scorecards")),
    Depends(require_open_entitlement("scorecards")),
]
_RESPONSES: dict[int | str, dict[str, object]] = {
    403: {"model": ErrorResponse, "description": "The feature is not in the caller's plan"},
    404: {
        "model": ErrorResponse,
        "description": "The feature is switched off, or no such series",
    },
    **RATE_LIMIT_RESPONSE,
    **ERROR_RESPONSES,
}


def series_not_found(series_id: int) -> ApiError:
    return ApiError(
        404,
        "scorecard_series_not_found",
        f"Scorecard series {series_id} was not found",
        details={"series_id": series_id},
    )


def scorecards_busy() -> ApiError:
    return ApiError(
        429,
        "scorecards_busy",
        "Too many scorecard summaries are being computed. Try again in 1 second.",
        details={"retry_after_seconds": 1},
        headers={"Retry-After": "1"},
    )


def _slots(request: Request) -> anyio.Semaphore:
    state = request.app.state
    slots = getattr(state, "scorecard_summary_slots", None)
    if slots is None:
        slots = anyio.Semaphore(state.settings.scorecard_summaries_at_once)
        state.scorecard_summary_slots = slots
    return slots


async def summary_slot(request: Request, viewer: ViewerDep) -> AsyncIterator[None]:
    """One of ``scorecard_summaries_at_once`` process-wide slots for one series summary
    (each holds up to ``MAX_SERIES_RECORDS`` facts while it runs). A request that finds
    them taken waits up to :data:`SUMMARY_WAIT_SECONDS` without holding a thread, then
    answers 429 ``scorecards_busy``. A suppressed viewer computes no summary and takes no
    slot. Released once the answer is serialised."""
    if viewer.suppressed:
        yield
        return
    slots = _slots(request)
    try:
        slots.acquire_nowait()
    except anyio.WouldBlock:
        acquired = False
        with anyio.move_on_after(SUMMARY_WAIT_SECONDS):
            await slots.acquire()
            acquired = True
        if not acquired:
            raise scorecards_busy() from None
    try:
        yield
    finally:
        slots.release()


SummarySlotDep = Annotated[None, Depends(summary_slot, scope="function")]


@router.get(
    "/scorecards",
    response_model=ScorecardIndexOut,
    operation_id="list_scorecards",
    summary="Open scorecards: every signal and its series",
    description=(
        "Every scored signal (today: value flags) with each of its series: the method "
        "versions and builder rules it was recorded under, when it began, how many records "
        "and games it holds, and whether new games are still added to it. A new version of "
        "the signal method, the scoring method or the builder's rules starts a new series. "
        "Public: no sign-in. Behind the `open_scorecards` flag."
    ),
    dependencies=_DEPENDENCIES,
    responses=_RESPONSES,
)
def list_scorecards(db: DbDep, provider: ProviderDep) -> ScorecardIndexOut:
    return service.index(db, provider)


@router.get(
    "/scorecards/{signal}/series/{series_id}",
    response_model=ScorecardSeriesOut,
    operation_id="get_scorecard_series",
    summary="One scorecard series: method, figures, calibration, limits and abstentions",
    description=(
        "The series' method and scoring text, its known limits, the summary of its records "
        "(mean closing line value, the share that beat the closing line, results, "
        "calibration and the edge as estimated at the flag, each with its sample size in "
        "records and in games and a 95% game-clustered interval, or withheld below 30 "
        "records or 30 games) and what it considered without scoring. Every count shown "
        "beside a figure comes from the same calculation as the figure, over the games up "
        "to the newest one in the answer (`as_of`). 429 `scorecards_busy` when too many "
        "summaries are being computed. Public: no sign-in. Behind the `open_scorecards` flag."
    ),
    dependencies=_DEPENDENCIES,
    responses=_RESPONSES,
)
def get_scorecard_series(
    db: DbDep,
    provider: ProviderDep,
    viewer: ViewerDep,
    prov: ProvBuildDep,
    _slot: SummarySlotDep,
    signal: Annotated[SignalKey, Path()],
    series_id: Annotated[int, Path(ge=1, le=2_147_483_647)],
) -> ScorecardSeriesOut:
    spec = rules.SIGNALS[signal]
    series = service.find(db, spec, provider.name, series_id)
    if series is None:
        raise series_not_found(series_id)
    return checked(
        prov,
        service.series_detail(db, provider, spec, series, prov, suppressed=_hidden(viewer)),
    )


@router.get(
    "/scorecards/{signal}/series/{series_id}/records",
    response_model=ScorecardRecordPageOut,
    operation_id="list_scorecard_records",
    summary="The time-stamped records of one scorecard series, newest first",
    description=(
        "Each value flag of the series: when the snapshot archive first flagged it, the "
        "sportsbook, price, consensus and edge then, the closing capture and the comparison "
        "with the closing line, and the result. Records are written once, after the game, "
        "and never changed. `before` is a record id (the `next_before` of the previous page). "
        "Public: no sign-in. Behind the `open_scorecards` flag."
    ),
    dependencies=_DEPENDENCIES,
    responses=_RESPONSES,
)
def list_scorecard_records(
    db: DbDep,
    provider: ProviderDep,
    viewer: ViewerDep,
    prov: ProvBuildDep,
    signal: Annotated[SignalKey, Path()],
    series_id: Annotated[int, Path(ge=1, le=2_147_483_647)],
    before: Annotated[int | None, Query(ge=1, le=9_223_372_036_854_775_807)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ScorecardRecordPageOut:
    spec = rules.SIGNALS[signal]
    series = service.find(db, spec, provider.name, series_id)
    if series is None:
        raise series_not_found(series_id)
    return checked(
        prov,
        service.record_page(db, provider, series, before, limit, prov, suppressed=_hidden(viewer)),
    )


def _hidden(viewer: Verdict) -> bool:
    return viewer.suppressed
