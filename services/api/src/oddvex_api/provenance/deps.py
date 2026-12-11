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
from contextlib import asynccontextmanager
from typing import Annotated, Any, NamedTuple

import anyio
from fastapi import Depends, Query, Request
from starlette.concurrency import run_in_threadpool

from ..deps import NowDep, ViewerDep
from ..errors import ApiError
from ..flags.service import feature_disabled, flags_on
from ..ratelimit import rate_limit
from . import collector
from . import tag as _tag
from .collector import NO_PROVENANCE, Collector, Provenance

FLAG = "calculation_provenance"
#: F07's flag; it requires :data:`FLAG`.
EXPLAIN_FLAG = "tap_to_explain"

_check_rate = rate_limit("provenance")


class _Flags(NamedTuple):
    provenance: bool
    explain: bool


def _flag_is_on(app: Any) -> _Flags:
    """Whether this flag is on, and whether F07's ``tap_to_explain`` is (it requires this
    one), read in the one statement this check always ran. Records are tagged for
    explanation only while ``tap_to_explain`` reads on, so with it off every
    ``provenance=true`` answer is P0.2's own, byte for byte."""
    with app.state.session_factory() as db:
        states = flags_on(db, (FLAG, EXPLAIN_FLAG), app.state.settings)
    return _Flags(states[FLAG], states[EXPLAIN_FLAG])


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
    flags = await run_in_threadpool(_flag_is_on, request.app)
    if not flags.provenance:
        raise feature_disabled(FLAG)
    operation = getattr(request.scope.get("route"), "operation_id", None)
    state = request.app.state
    if not flags.explain:
        return Collector(
            now=state.provider.now(), limit=collector.limit_for(operation), operation=operation
        )
    return Collector(
        now=state.provider.now(),
        limit=collector.limit_for(operation),
        operation=operation,
        tag_key=_tag.key_from(state.settings.jwt_secret),
        tag_max=_tag.largest_taggable(state.settings.max_explain_body_bytes),
        data_mode=state.provider.data_mode,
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


@asynccontextmanager
async def acquire_build_slot(request: Request) -> AsyncIterator[None]:
    """Hold one of ``provenance_builds_at_once`` process-wide slots. A request that finds
    them taken waits up to ``provenance_build_wait_seconds`` (without a thread), then
    answers 429 ``provenance_busy``. F07's explain routes take the same slots."""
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
        yield
    finally:
        slots.release()


async def provenance_build_slot(request: Request, prov: ProvDep) -> AsyncIterator[Provenance]:
    """One of ``provenance_builds_at_once`` process-wide slots for a provenance build
    (:func:`acquire_build_slot`). Declared with ``scope="function"``, so the slot is
    released once the answer is serialised, before it is sent."""
    if not prov.enabled:
        yield prov
        return
    async with acquire_build_slot(request):
        yield prov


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
