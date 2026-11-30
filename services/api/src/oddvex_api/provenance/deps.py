"""The ``provenance`` query parameter and what guards it (P0.2).

Without the parameter (or with ``false``) :func:`get_provenance` returns
:data:`NO_PROVENANCE` at once: no flag read, no session, no thread, today's response. With
``provenance=true``, in this order: the per-address rate limit (429; it counts parameter
requests whether or not the flag is on, so a caller cannot make the flag read below run
more often than the limit), the flag (read in a worker thread, never on the event loop; 404
``feature_disabled`` while off), and for every in-scope operation but the streamed bet list
a build slot (:func:`provenance_build_slot`). Each operation's byte budget is
:func:`collector.limit_for`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated, Any

import anyio
from fastapi import Depends, Query, Request
from starlette.concurrency import run_in_threadpool

from ..deps import NowDep, ViewerDep
from ..errors import ApiError
from ..flags.service import feature_disabled, is_enabled
from ..ratelimit import rate_limit
from . import collector
from .collector import NO_PROVENANCE, Collector, Provenance

FLAG = "calculation_provenance"

_check_rate = rate_limit("provenance")


def _flag_is_on(app: Any) -> bool:
    with app.state.session_factory() as db:
        return is_enabled(db, FLAG, app.state.settings)


async def get_provenance(
    request: Request,
    provenance: Annotated[
        bool,
        Query(
            description=(
                "`true` adds a `provenance` member to every object that holds numbers: the "
                "method id, version, exact inputs and as-of time behind each number. Behind "
                "the `calculation_provenance` flag (404 `feature_disabled` while it is off); "
                "rate limited per address; 422 `provenance_too_large` when the answer would "
                "need more than 4 MiB of it (6 MiB for the bet summary and analytics)."
            )
        ),
    ] = False,
) -> Provenance:
    if not provenance:
        return NO_PROVENANCE
    _check_rate(request)
    if not await run_in_threadpool(_flag_is_on, request.app):
        raise feature_disabled(FLAG)
    operation = getattr(request.scope.get("route"), "operation_id", None)
    return Collector(
        now=request.app.state.provider.now(),
        limit=collector.limit_for(operation),
        operation=operation,
    )


ProvDep = Annotated[Provenance, Depends(get_provenance)]


def _slots(request: Request) -> anyio.Semaphore:
    state = request.app.state
    slots = getattr(state, "provenance_slots", None)
    if slots is None:
        slots = anyio.Semaphore(state.settings.provenance_builds_at_once)
        state.provenance_slots = slots
    return slots


def provenance_busy() -> ApiError:
    return ApiError(
        429,
        "provenance_busy",
        "Too many answers with provenance are being built. Try again in 1 second.",
        details={"retry_after_seconds": 1},
        headers={"Retry-After": "1"},
    )


async def provenance_build_slot(request: Request, prov: ProvDep) -> AsyncIterator[Provenance]:
    """One of ``provenance_builds_at_once`` process-wide slots for a provenance build. A
    request that finds them taken waits up to ``provenance_build_wait_seconds`` (without a
    thread), then answers 429 ``provenance_busy``. Declared with ``scope="function"``, so the
    slot is released once the answer is serialised, before it is sent."""
    if not prov.enabled:
        yield prov
        return
    slots = _slots(request)
    try:
        slots.acquire_nowait()
    except anyio.WouldBlock:
        acquired = False
        with anyio.move_on_after(request.app.state.settings.provenance_build_wait_seconds):
            await slots.acquire()
            acquired = True
        if not acquired:
            raise provenance_busy() from None
    try:
        yield prov
    finally:
        slots.release()


ProvBuildDep = Annotated[Provenance, Depends(provenance_build_slot, scope="function")]


def get_prov_board(request: Request, prov: ProvBuildDep, viewer: ViewerDep, now: NowDep) -> Any:
    """A :class:`Board` that records provenance when the request asked for it, built for
    the request's viewer like ``deps.get_board``: a suppressed viewer's Board leaves the
    market out of everything it builds (P0.6)."""
    from ..board import Board

    state = request.app.state
    return Board(state.provider, state.settings, state.cache, prov, viewer=viewer, now=now)


#: The board of an in-scope route: ``BoardDep`` plus the ``provenance`` parameter.
ProvBoardDep = Annotated[Any, Depends(get_prov_board)]


def checked[T](prov: Provenance, result: T) -> T:
    """``result`` after the boundary pass of its provenance (422 above the budget)."""
    prov.check_total(result)
    return result
