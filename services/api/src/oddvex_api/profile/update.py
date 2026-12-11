"""The body of ``PATCH /v1/me/profile`` with the Dollar View setting (F06).

While the ``dollar_view`` flag is off, a body must be validated exactly as before F06,
errors included: a ``dollar_view`` key is an unknown key (``extra_forbidden``) whatever its
value, alongside every other error of the body. So the route validates with this model,
which, while the flag is off, hands the body to the unchanged pre-F06 model
(:class:`schemas.ProfileSettingsUpdate`) and returns that model's answer or errors as they
are.

The flag is read by :func:`dollar_view_field`, an async dependency the route declares.
FastAPI solves every dependency before it validates the body, so the flag is known when
the body is validated; the dependency leaves it in a context variable that is set on every
request (never inherited from another one) and read only by :meth:`_by_flag`.

This class has the same name as the pre-F06 model on purpose: it is the only one the API
publishes, so the OpenAPI component keeps its name, and an error that names the model
names it as before.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from fastapi import Request
from pydantic import Field, StrictBool, model_validator
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..deps import DbDep
from ..flags.service import is_enabled
from . import schemas
from .catalog import DOLLAR_VIEW_FLAG

#: Whether the request being validated may set ``dollar_view``. Off unless the dependency
#: below found the flag on for this request.
_FIELD_ALLOWED: ContextVar[bool] = ContextVar("profile_dollar_view_allowed", default=False)


def _flag_is_on(request: Request, db: Session) -> bool:
    return is_enabled(db, DOLLAR_VIEW_FLAG, request.app.state.settings)


async def dollar_view_field(request: Request, db: DbDep) -> bool:
    """Whether the ``dollar_view`` flag is on for this request (one ``feature_flags``
    SELECT, in a worker thread, on the request's own session, so the route holds one
    pooled connection, not two). Also tells :class:`ProfileSettingsUpdate` how to validate
    this request's body."""
    allowed = await run_in_threadpool(_flag_is_on, request, db)
    _FIELD_ALLOWED.set(allowed)
    return allowed


class ProfileSettingsUpdate(schemas.ProfileSettingsUpdate):
    """Only the fields that are sent change; at least one is required. Send the fields
    the user changed, not the whole document: a field sent with a stale value overwrites
    a newer one. ``null`` is accepted for ``unit_size`` only (it clears it).
    ``dollar_view`` is accepted only while the ``dollar_view`` flag is on; while it is off
    the key is refused like any unknown key."""

    dollar_view: StrictBool = Field(
        default=False,
        description=(
            "Dollar View (F06): `true` to see prices restated as dollars per $100. Only "
            "while the `dollar_view` flag is on; otherwise a 422 like any unknown key."
        ),
        json_schema_extra=schemas._no_default,
    )

    @model_validator(mode="wrap")
    @classmethod
    def _by_flag(cls, data: Any, handler: Any) -> ProfileSettingsUpdate:
        if _FIELD_ALLOWED.get():
            return handler(data)  # type: ignore[no-any-return]
        # The pre-F06 model decides: its errors, exactly (``from_attributes`` is how
        # FastAPI validates a body, so a body that is not an object gets the error it got
        # before). A body it accepts has no ``dollar_view`` key, so this model then reads
        # the same fields from it.
        schemas.ProfileSettingsUpdate.model_validate(data, from_attributes=True)
        return handler(data)  # type: ignore[no-any-return]


class _DollarViewBodyBeforeClear(schemas.ProfileSettingsUpdateBeforeClear):
    """The body as it was before F08 while the ``dollar_view`` flag is on: the pre-F08
    ``display_mode`` (``standard`` only) with ``dollar_view`` accepted, in the same field
    order as :class:`ProfileSettingsUpdate`. No route declares it."""

    dollar_view: StrictBool = Field(default=False, json_schema_extra=schemas._no_default)


def body_before_clear() -> type[schemas.ProfileSettingsUpdateBeforeClear]:
    """The schema a ``PATCH`` body had before F08 (Clear Mode), for this request: with
    ``dollar_view`` only while :func:`dollar_view_field` found the flag on, as
    :class:`ProfileSettingsUpdate` validates it. Used by
    ``display.errors_before_clear``; reads nothing."""
    if _FIELD_ALLOWED.get():
        return _DollarViewBodyBeforeClear
    return schemas.ProfileSettingsUpdateBeforeClear
