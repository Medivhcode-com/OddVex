"""The one place that decides whether Clear Mode (F08) is allowed for a user.

Clear Mode is the ``clear`` value of the profile's ``display_mode``. It is allowed only
while the ``clear_mode`` flag is on and the user's entitlements include the
``clear_mode`` feature (P0.3's helper; free on every plan). The three profile routes ask
:func:`clear_mode_once` and consult the answer only when the value involved is
``clear``: a stored ``clear`` being answered, a ``PATCH`` that sends ``clear``, or the
options list. Clients never read the flag: they render ``clear`` only when the server's
document says so.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import User
from ..deps import DbDep
from ..entitlements.service import Entitlements, entitlements_of
from ..flags import service as flags
from .catalog import CLEAR_MODE, CLEAR_MODE_FEATURE, CLEAR_MODE_FLAG, DEFAULT_DISPLAY_MODE
from .update import body_before_clear

ClearModeAnswer = Literal["allowed", "flag_off", "not_entitled"]
#: The answer and, when the flag is on, the entitlements it was read from (so a refusal
#: raises from the same object with ``.require()`` and reads nothing again).
ClearAnswer = tuple[ClearModeAnswer, Entitlements | None]


def clear_mode_answer(db: Session, user: User, now: datetime, settings: Settings) -> ClearAnswer:
    """The flag first (one primary-key read); the entitlements only while it is on (two
    more flag reads, plus the grants read while ``entitlement_keys`` is on).

    ``entitlements_of`` is P0.3's helper for code outside a request; it is used here,
    inside one, on purpose: ``EntitlementsDep`` reads eagerly, which would add its reads
    to every profile request, while this answer is read lazily and only when ``clear``
    is involved (``clear_mode_once``). The 403 still comes from P0.3's ``require``."""
    if not flags.is_enabled(db, CLEAR_MODE_FLAG, settings):
        return "flag_off", None
    ent = entitlements_of(db, user, now, settings)
    return ("allowed" if ent.check(CLEAR_MODE_FEATURE).enabled else "not_entitled"), ent


def clear_mode_allowed(db: Session, user: User, now: datetime, settings: Settings) -> bool:
    return clear_mode_answer(db, user, now, settings)[0] == "allowed"


def clear_mode_once(
    db: Session, user: User, now: datetime, settings: Settings
) -> Callable[[], ClearAnswer]:
    """One lazy, memoised answer per request: nothing is read until it is first called,
    and the write check and the response share it."""
    held: list[ClearAnswer] = []

    def answer() -> ClearAnswer:
        if not held:
            held.append(clear_mode_answer(db, user, now, settings))
        return held[0]

    return answer


def allowed_of(answer: Callable[[], ClearAnswer]) -> Callable[[], bool]:
    return lambda: answer()[0] == "allowed"


def offered_display_modes(allowed: bool) -> list[str]:
    return [DEFAULT_DISPLAY_MODE, CLEAR_MODE] if allowed else [DEFAULT_DISPLAY_MODE]


#: Where :func:`hold_request_session` keeps the request's own session.
_REQUEST_DB = "profile_db"


def hold_request_session(request: Request, db: DbDep) -> None:
    """A dependency of the profile routes that reads nothing: it keeps the request's own
    session (the one the route's ``DbDep`` gets, cached for the request) where
    :func:`errors_before_clear` finds it. FastAPI solves the dependencies before it
    reports the body's errors, so the session is there when a body is refused, and it is
    still open: the request's exit stack closes it after the response.

    The flag read of a refusal therefore uses the connection the request already holds.
    Opening a second session there would hold two pooled connections at once and, under
    a burst, drain the pool (round-2 review)."""
    setattr(request.state, _REQUEST_DB, db)


def may_answer_before_clear(request: Request, exc: RequestValidationError) -> bool:
    """Whether the two schemas can answer this refusal differently: only a ``PATCH`` whose
    JSON body is an object that names ``display_mode``. Pure; read nothing."""
    body = exc.body
    return request.method == "PATCH" and isinstance(body, dict) and "display_mode" in body


def errors_before_clear(
    request: Request, exc: RequestValidationError
) -> RequestValidationError | None:
    """While the ``clear_mode`` flag is off, the refusal a ``PATCH`` body gets is the one
    given before F08, whatever the body holds.

    Called by the profile routes' route class when FastAPI refused a request. Only a body
    :func:`may_answer_before_clear` accepts can be answered differently by the two schemas
    (the message of a bad ``display_mode``, and a body that sends ``clear`` together with
    another bad field); for any other, ``None`` (the refusal stands) without a read. For
    those, one flag read on the request's own session (:func:`hold_request_session`; no
    second connection): on, ``None``; off, the body's errors under
    ``update.body_before_clear()``, the schema before F08 (with F06's ``dollar_view``
    while that flag is on for the request), in place of FastAPI's body errors (errors
    outside the body are kept first, in FastAPI's order).
    Without that session (not reached: the dependency runs before the body is checked),
    ``None``. Blocking I/O: run it in the thread pool."""
    if not may_answer_before_clear(request, exc):
        return None
    db: Session | None = getattr(request.state, _REQUEST_DB, None)
    if db is None:
        return None
    if flags.is_enabled(db, CLEAR_MODE_FLAG, request.app.state.settings):
        return None
    body = exc.body
    try:
        body_before_clear().model_validate(body)
    except ValidationError as before:
        kept: list[Any] = [e for e in exc.errors() if tuple(e.get("loc", ()))[:1] != ("body",)]
        body_errors = [{**e, "loc": ("body", *e["loc"])} for e in before.errors(include_url=False)]
        return RequestValidationError([*kept, *body_errors], body=body)
    # Not reached: the schema before F08 accepts less than the current one.
    return None
