"""Who gets dollar amounts: the ``dollar_view`` query parameter (F06).

:func:`get_dollar_view` is the one place that decides it, and the only place that makes
an "on" value (a test checks that). Without a true parameter it answers
:data:`DOLLARS_OFF` at once: no read and no database connection, today's request. With
``dollar_view=true``, in a worker thread, the request's own session (``DbDep``, the one
the route and ``CurrentUserDep`` use, so a request never holds two pooled connections)
reads, in order:

1. the ``dollar_view`` flag (one ``feature_flags`` SELECT). Off: the parameter is
   ignored, as an unknown parameter was before F06;
2. the caller, checked strictly as ``get_optional_user`` checks it (signature, expiry,
   token version, an active and unsuspended account), where a missing or failing token
   counts as a visitor, never a 401: the parameter must not make a public screen fail;
3. the entitlement ``dollar_view`` through P0.3's helper (``entitlements_of(...).check``),
   pattern 2: a "no" leaves the dollars out and the answer has no 403.

The parameter is read leniently: only a value FastAPI reads as true (``true``, ``1``,
``yes``, ``on``, ``t``, ``y``, any case) asks for dollars; any other value is ignored and
never a 422, so a request with the flag off is answered exactly as before F06.

When the request also records provenance (P0.2), ``dollar_view`` is added to the
collector's options, so ``seal`` requires the dollar members to be bound.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import TypeAdapter, ValidationError, WithJsonSchema
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..deps import DbDep, NowDep, ViewerDep, _authenticate
from ..errors import ApiError
from ..flags.service import is_enabled
from ..provenance.collector import Collector
from ..provenance.deps import ProvBuildDep, ProvDep
from .view import DOLLARS_OFF, DollarView

FLAG = "dollar_view"
FEATURE = "dollar_view"
OPTION = "dollar_view"


_TRUE = TypeAdapter(bool)

#: Published as a boolean (``false`` by default); read leniently (see the module text).
DollarViewParam = Annotated[
    str | None,
    WithJsonSchema({"type": "boolean", "default": False}),
    Query(
        alias="dollar_view",
        description=(
            "Dollar View (F06): `true` adds to every price a `dollars` member (or "
            "`<price>_dollars`) restating it per $100 risked: dollars won, and the expected "
            "cost against the fair price, a consensus estimate or the figures entered. "
            "Behind the `dollar_view` flag and entitlement: while either says no, the "
            "parameter is ignored and the answer is the same as without it."
        ),
    ),
]


def asked(value: str | None) -> bool:
    if value is None:
        return False
    try:
        return _TRUE.validate_python(value)
    except ValidationError:
        return False


def _credentials(request: Request) -> HTTPAuthorizationCredentials | None:
    """The bearer token, read as ``HTTPBearer(auto_error=False)`` reads it."""
    header = request.headers.get("Authorization")
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return HTTPAuthorizationCredentials(scheme=scheme, credentials=token)


def _granted(request: Request, db: Session) -> bool:
    from ..entitlements.service import entitlements_of

    state = request.app.state
    if not is_enabled(db, FLAG, state.settings):
        return False
    try:
        user = _authenticate(
            request, db, state.settings, _credentials(request), allow_suspended=False
        )
    except ApiError:
        user = None
    return entitlements_of(db, user, state.provider.now(), state.settings).check(FEATURE).enabled


async def get_dollar_view(
    request: Request, prov: ProvDep, db: DbDep, dollar_view: DollarViewParam = None
) -> DollarView:
    if not asked(dollar_view):
        return DOLLARS_OFF
    if not await run_in_threadpool(_granted, request, db):
        return DOLLARS_OFF
    if isinstance(prov, Collector):
        prov.options = prov.options | {OPTION}
    return DollarView(on=True)


DollarViewDep = Annotated[DollarView, Depends(get_dollar_view)]


def get_dollar_board(
    request: Request,
    prov: ProvBuildDep,
    viewer: ViewerDep,
    now: NowDep,
    dollars: DollarViewDep,
) -> Any:
    """``ProvBoardDep`` with the request's Dollar View: a :class:`Board` that records
    provenance when asked, built for the request's viewer (P0.6), and restates its prices
    when ``dollars`` is on."""
    from ..board import Board

    state = request.app.state
    return Board(
        state.provider, state.settings, state.cache, prov, viewer=viewer, now=now, dollars=dollars
    )


#: The board of a dollar operation.
DollarBoardDep = Annotated[Any, Depends(get_dollar_board)]
