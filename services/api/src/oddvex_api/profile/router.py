"""Profile settings routes. Owner-scoped, behind the ``profile_settings`` flag."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from ..deps import CurrentUserDep, DbDep, NowDep, ProviderDep, write_audit
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ApiError, ErrorResponse
from ..flags.service import is_enabled, require_flag
from ..ratelimit import user_rate_limit
from . import service
from .catalog import DOLLAR_VIEW_FLAG, FLAG
from .reader import stored_row
from .schemas import ProfileSettingsOptionsOut, ProfileSettingsOut
from .update import ProfileSettingsUpdate, dollar_view_field

_FLAG = [Depends(require_flag(FLAG))]
_FLAG_OFF: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "The feature flag is off"}
}

router = APIRouter(tags=["profile"], responses={**AUTH_ERROR_RESPONSES, **_FLAG_OFF})

_SYNC_NOTE = (
    "The server holds the profile and every client reads this document, so a change made "
    "on one device is what the others get on their next read. There is no push. Behind "
    "the `profile_settings` flag."
)


@router.get(
    "/me/profile",
    response_model=ProfileSettingsOut,
    operation_id="get_profile_settings",
    summary="Your profile settings",
    description=(
        "State, sportsbooks held, odds format, unit size, display mode, and the Quiet "
        "Mode and Plan Mode state. A user who has set nothing gets the defaults at "
        "`version` 0, with `state` `unknown`: no state is ever assumed. `odds_format` "
        "is null until the user chooses one. " + _SYNC_NOTE
    ),
    dependencies=_FLAG,
)
def get_profile_settings(
    user: CurrentUserDep, db: DbDep, provider: ProviderDep, now: NowDep, request: Request
) -> ProfileSettingsOut:
    dollar_view_flag = is_enabled(db, DOLLAR_VIEW_FLAG, request.app.state.settings)
    return service.profile_out(
        stored_row(db, user.id), provider, now, dollar_view_flag=dollar_view_flag
    )


@router.patch(
    "/me/profile",
    response_model=ProfileSettingsOut,
    operation_id="update_profile_settings",
    summary="Change your profile settings",
    description=(
        "Only the fields in the body change, so two devices changing different settings "
        "both keep their change; send the fields the user changed, not the whole "
        "document. For the same field the later write wins. `quiet` and `plan_mode` "
        "cannot be set here. The state is what the user tells OddVex; it is not checked "
        "against their location, and choosing a state does not mean sports betting is "
        "legal there. " + _SYNC_NOTE
    ),
    dependencies=[*_FLAG, Depends(user_rate_limit("writes"))],
    responses=RATE_LIMIT_RESPONSE,
)
def update_profile_settings(
    body: ProfileSettingsUpdate,
    user: CurrentUserDep,
    db: DbDep,
    provider: ProviderDep,
    now: NowDep,
    request: Request,
    dollar_view_flag: Annotated[bool, Depends(dollar_view_field)],
) -> ProfileSettingsOut:
    user_id = user.id
    try:
        row, changed = service.update_profile(db, provider, user_id, body, now)
    except service.ProfileOwnerMissing:
        # The account was deleted while this request was running.
        db.rollback()
        raise ApiError(
            401,
            "invalid_token",
            "The access token is invalid or has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    if changed:
        # Names only, never values: the audit log outlives the account.
        write_audit(
            db,
            request,
            "profile.update",
            user_id=user_id,
            entity_type="profile_settings",
            entity_id=user_id,
            details={"fields": changed},
        )
    # Also ends the transaction that holds the lock when nothing was written.
    db.commit()
    return service.profile_out(row, provider, now, dollar_view_flag=dollar_view_flag)


@router.get(
    "/me/profile/options",
    response_model=ProfileSettingsOptionsOut,
    operation_id="get_profile_options",
    summary="What the profile form offers",
    description=(
        "The states, the data provider's sportsbooks, the odds formats, the display "
        "modes and the limits. Behind the `profile_settings` flag."
    ),
    dependencies=_FLAG,
)
def get_profile_options(user: CurrentUserDep, provider: ProviderDep) -> ProfileSettingsOptionsOut:
    return service.options_out(provider)
