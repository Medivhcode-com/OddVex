"""Quiet Mode routes (F11). Owner-scoped: each reads and writes only the caller's own
break, the ``user`` slot of P0.4's profile row.

They are account controls, not opportunity surfaces: they answer in full while the user
is quiet. Starting a break needs the ``quiet_mode`` flag (which reads as off while
``suppression_hook`` is off); ending one never does, so a break can always be ended.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from ..deps import CurrentUserDep, DbDep, NowDep, SettingsDep
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ApiError, ErrorResponse
from ..flags.service import feature_disabled, is_enabled, require_flag
from ..profile import service as profile
from ..profile.reader import stored_row
from ..ratelimit import enforce_user_limit
from .schemas import QuietModeOut, QuietModeUpdate
from .service import quiet_mode_out

FLAG = "quiet_mode"

_FLAG_OFF: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "The feature flag is off"}
}

router = APIRouter(tags=["profile"], responses={**AUTH_ERROR_RESPONSES, **_FLAG_OFF})

_NOTE = (
    "While Quiet Mode is on, the opportunity surfaces withhold current prices, lines and "
    "opportunity lists from this user and no notification is sent to them (the "
    "suppression hook, flag `suppression_hook`). Behind the `quiet_mode` flag, which "
    "reads as off while `suppression_hook` is off."
)


@router.get(
    "/me/quiet",
    response_model=QuietModeOut,
    operation_id="get_quiet_mode",
    summary="Your Quiet Mode",
    description="Whether Quiet Mode is on for you now, and which break is running. " + _NOTE,
    dependencies=[Depends(require_flag(FLAG))],
)
def get_quiet_mode(user: CurrentUserDep, db: DbDep, now: NowDep) -> QuietModeOut:
    return quiet_mode_out(stored_row(db, user.id), now)


@router.put(
    "/me/quiet",
    response_model=QuietModeOut,
    operation_id="set_quiet_mode",
    summary="Start or end your Quiet Mode",
    description=(
        '`{"on": true}` starts your own break, which lasts until you end it; starting it '
        'again while it runs changes nothing. `{"on": false}` ends your own break; a '
        "break Plan Mode started keeps running. Ending is accepted while the flag is off, "
        "so a break can always be ended. Ending counts towards the per-user `writes` "
        "limit; starting has its own per-user limit (`ODDVEX_RATE_LIMIT_QUIET_STARTS_PER_MINUTE`, "
        "default 30 a minute), so other writes never refuse a break. " + _NOTE
    ),
    responses=RATE_LIMIT_RESPONSE,
)
def set_quiet_mode(
    body: QuietModeUpdate,
    user: CurrentUserDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
    request: Request,
) -> QuietModeOut:
    user_id = user.id
    if body.on:
        # The same check ``require_flag`` makes, for starting only.
        if not is_enabled(db, FLAG, settings):
            raise feature_disabled(FLAG)
        # Its own generous bucket: bet and sync writes never refuse a break.
        enforce_user_limit(request, "quiet_starts", user_id)
    else:
        enforce_user_limit(request, "writes", user_id)
    try:
        profile.set_quiet(db, user_id, on=body.on, source="user", now=now)
    except profile.ProfileOwnerMissing:
        # The account was deleted while this request was running.
        db.rollback()
        raise ApiError(
            401,
            "invalid_token",
            "The access token is invalid or has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    row = stored_row(db, user_id)
    # Also ends the transaction that holds the lock when nothing was written.
    db.commit()
    return quiet_mode_out(row, now)
