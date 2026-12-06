"""Leak Report routes (F03), behind the ``leak_report`` and ``snapshot_archive`` flags
(404 while either is off, visitors included).

Both routes are opportunity surfaces (P0.6): a suppressed viewer gets a fixed paused
body and nothing is read. The week and the plan's history allowance are checked first;
neither reads a price.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Query, Request

from ..archive.capture import FLAG as ARCHIVE_FLAG
from ..archive.view import ArchiveBusy
from ..deps import CurrentUserDep, DbDep, NowDep, ProviderDep, SettingsDep, ViewerDep
from ..entitlements.service import Access, EntitlementsDep, allowance_reached, require_entitlement
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ApiError, ErrorResponse
from ..flags.service import require_flag
from ..provenance.deps import ProvBuildDep, checked
from ..ratelimit import user_exclusive, user_rate_limit
from . import limits, service, weeks
from .schemas import LeakBreakdownOut, LeakWeekOut

FLAG = "leak_report"

router = APIRouter(
    prefix="/leak-report",
    tags=["leak-report"],
    responses=AUTH_ERROR_RESPONSES,
    # The flags first, so a visitor also gets 404 while either is off.
    dependencies=[
        Depends(require_flag(FLAG)),
        Depends(require_flag(ARCHIVE_FLAG)),
        Depends(user_rate_limit("leak_report")),
    ],
)

_RESPONSES: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorResponse, "description": "Your plan does not include this week or view"},
    404: {"model": ErrorResponse, "description": "The feature is switched off"},
    422: {"model": ErrorResponse, "description": "Invalid week, or a week in the future"},
    **RATE_LIMIT_RESPONSE,
    503: {
        "model": ErrorResponse,
        "description": "The retention prune kept changing the rows this read needs; try again",
    },
}

WeekQuery = Annotated[
    str | None,
    Query(
        max_length=8,
        description="The ISO week, such as `2026-W11` (Monday 00:00 UTC to the next Monday). "
        "Default: the current week.",
    ),
]


def leak_busy() -> ApiError:
    return ApiError(
        429,
        "leak_report_busy",
        "Too many Leak Reports are being built. Try again in 2 seconds.",
        details={"retry_after_seconds": 2},
        headers={"Retry-After": "2"},
    )


def _slots(request: Request) -> anyio.Semaphore:
    state = request.app.state
    slots = getattr(state, "leak_slots", None)
    if slots is None:
        slots = anyio.Semaphore(limits.LEAK_BUILDS_AT_ONCE)
        state.leak_slots = slots
    return slots


async def leak_build_slot(request: Request) -> AsyncIterator[None]:
    """One of :data:`limits.LEAK_BUILDS_AT_ONCE` process-wide build slots. A request that
    finds them taken waits up to :data:`limits.LEAK_BUILD_WAIT_SECONDS` (without a thread),
    then answers 429 ``leak_report_busy``. Taken before P0.2's provenance slot, so a
    request waiting here never holds one of those."""
    slots = _slots(request)
    try:
        slots.acquire_nowait()
    except anyio.WouldBlock:
        acquired = False
        with anyio.move_on_after(limits.LEAK_BUILD_WAIT_SECONDS):
            await slots.acquire()
            acquired = True
        if not acquired:
            raise leak_busy() from None
    try:
        yield
    finally:
        slots.release()


LeakSlotDep = Annotated[None, Depends(leak_build_slot, scope="function")]

# Built once, at import, like every other route's entitlement dependency: the catalog is
# read here, not each time an app is assembled.
HeadlineAccess = Annotated[Access, Depends(require_entitlement("leak_report"))]
BreakdownAccess = Annotated[Access, Depends(require_entitlement("leak_report.breakdown"))]


def _week(text: str | None, now: Any, history: Access) -> service.Week:
    monday = weeks.monday_of(now) if text is None else weeks.parse_week(text)
    back = weeks.weeks_back(monday, now)
    if back < 0:
        raise ApiError(422, "week_in_future", "That week has not started yet")
    allowed = min(
        history.limit if history.limit is not None else limits.HISTORY_MAX_WEEKS,
        limits.HISTORY_MAX_WEEKS,
    )
    if back >= allowed:
        raise allowance_reached(history)
    previous = weeks.label(monday - timedelta(days=7)) if back + 1 < allowed else None
    return service.Week(monday, now, previous)


def _answer(
    request: Request,
    db: DbDep,
    provider: ProviderDep,
    settings: SettingsDep,
    user_id: str,
    week: service.Week,
    viewer_suppressed: bool,
    prov: Any,
    breakdown: bool,
) -> LeakWeekOut | LeakBreakdownOut:
    if viewer_suppressed:
        return service.paused(week, provider.data_mode, breakdown)
    with user_exclusive(request, "leak_report", user_id):
        try:
            result = service.build(db, provider, settings, user_id, week, prov, breakdown)
        except ArchiveBusy:
            raise ApiError(
                503,
                "archive_busy",
                "The archive is being pruned. Try again in a moment.",
                headers={"Retry-After": "5"},
            ) from None
    return checked(prov, result)


_FIGURES = (
    "Computed on request from your bets of the week as they stand and from the snapshot "
    "archive; nothing is stored. Cost and CLV are given for straight bets with one leg "
    "the archive can price (moneyline, spread, total); any other bet says why in its "
    "reason. Rates are fractions with a 95% interval from `min_interval_sample` bets. "
    "Weeks further back than your plan allows answer 403 `allowance_reached`. Behind the "
    "`leak_report` and `snapshot_archive` flags."
)


@router.get(
    "",
    response_model=LeakWeekOut,
    operation_id="get_leak_report",
    summary="What your bets cost beyond the vig in one week",
    description=(
        "Dollars paid above the best price at your books when each bet was placed, your "
        "results, and your prices against the best close at your books, each with its "
        "sample and interval. "
        + _FIGURES
        + " With `provenance=true` the provenance holds every bet's archive inputs (its "
        "placement and close quotes)."
    ),
    responses=_RESPONSES,
)
def get_leak_report(
    request: Request,
    user: CurrentUserDep,
    viewer: ViewerDep,
    access: HeadlineAccess,
    ent: EntitlementsDep,
    slot: LeakSlotDep,
    prov: ProvBuildDep,
    db: DbDep,
    provider: ProviderDep,
    settings: SettingsDep,
    now: NowDep,
    week: WeekQuery = None,
) -> LeakWeekOut:
    asked = _week(week, now, ent.require("leak_report.history"))
    out = _answer(request, db, provider, settings, user.id, asked, viewer.suppressed, prov, False)
    assert isinstance(out, LeakWeekOut)
    return out


@router.get(
    "/breakdown",
    response_model=LeakBreakdownOut,
    operation_id="get_leak_report_breakdown",
    summary="One week's Leak Report by bet type and bet",
    description=(
        "The results by bet type and, for each bet, the best price at your books and at "
        "any book when it was placed, the dollars paid above it, the best close at your "
        "books and the CLV, or the reason a figure cannot be given. " + _FIGURES
    ),
    responses=_RESPONSES,
)
def get_leak_report_breakdown(
    request: Request,
    user: CurrentUserDep,
    viewer: ViewerDep,
    access: BreakdownAccess,
    ent: EntitlementsDep,
    slot: LeakSlotDep,
    prov: ProvBuildDep,
    db: DbDep,
    provider: ProviderDep,
    settings: SettingsDep,
    now: NowDep,
    week: WeekQuery = None,
) -> LeakBreakdownOut:
    asked = _week(week, now, ent.require("leak_report.history"))
    out = _answer(request, db, provider, settings, user.id, asked, viewer.suppressed, prov, True)
    assert isinstance(out, LeakBreakdownOut)
    return out
