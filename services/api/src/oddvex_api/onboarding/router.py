"""Import-First Setup routes (F14), behind the ``onboarding`` and ``profile_settings`` flags.

Dependencies run in this order: both flags (404 ``feature_disabled`` to everyone while
either is off, before sign-in); then the route's own rate limit: for the proposal F01's
per-address bucket (``rate_limit("check_my_bet")``, 429), which runs before sign-in, so a
proposal without a valid token counts toward its address's bucket as a Check My Bet request
does, and for the confirm the per-account writes bucket (``user_rate_limit("writes")``,
which resolves sign-in first, so a 401 is never counted); sign-in (401); the entitlement
(P0.3); and for the proposal the ``provenance`` parameter (P0.2). The proposal writes
nothing; the confirm is the only writer and stores only what its body carries.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from ..deps import BoardDep, CurrentUserDep, DbDep, NowDep, ProviderDep, SettingsDep
from ..entitlements.service import Access, require_entitlement
from ..errors import (
    AUTH_ERROR_RESPONSES,
    NOT_FOUND_RESPONSE,
    RATE_LIMIT_RESPONSE,
    ApiError,
    ErrorResponse,
)
from ..flags.service import is_enabled, require_flag
from ..profile.catalog import DOLLAR_VIEW_FLAG
from ..profile.catalog import FLAG as PROFILE_FLAG
from ..profile.display import allowed_of, clear_mode_once
from ..profile.service import ProfileOwnerMissing
from ..provenance.deps import ProvBuildDep, checked
from ..ratelimit import rate_limit, user_exclusive, user_rate_limit
from . import proposal, service
from .schemas import (
    OnboardingConfirmIn,
    OnboardingConfirmOut,
    OnboardingProposalIn,
    OnboardingProposalOut,
)

FLAG = "onboarding"
FEATURE = "onboarding"

_FLAGS = [Depends(require_flag(FLAG)), Depends(require_flag(PROFILE_FLAG))]
_FLAG_OFF: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "A feature flag is off"}
}
#: Built once, at import, against the shipped catalog.
OnboardingAccessDep = Annotated[Access, Depends(require_entitlement(FEATURE))]

router = APIRouter(tags=["onboarding"], responses={**AUTH_ERROR_RESPONSES, **_FLAG_OFF})

_NOTE = (
    "Behind the `onboarding` and `profile_settings` flags (404 `feature_disabled` naming the "
    "flag while either is off) and the `onboarding` entitlement, which every plan includes."
)


def _account_gone() -> ApiError:
    return ApiError(
        401,
        "invalid_token",
        "The access token is invalid or has expired",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post(
    "/me/onboarding/proposal",
    response_model=OnboardingProposalOut,
    operation_id="propose_onboarding",
    summary="Suggested settings from your recent bets or one bet slip",
    description=(
        "Reads the user's 100 most recent bets in the tracker (`source` `bets`, for example "
        "right after a sportsbook account was connected and imported) or one pasted bet "
        "slip (`source` `slip`, read once and not kept) and suggests sportsbooks, teams to "
        "follow and a unit size, for the user to confirm. **Writes nothing**: nothing is "
        "saved until `POST /v1/me/onboarding/confirm`. The state is never suggested: no "
        "bet says where it was placed. The unit size is the median stake of the bets "
        "counted (`onboarding.unit_size`), the user's usual stake, not a limit or a "
        "recommendation. One proposal per account at a time, and proposals count toward "
        "Check My Bet's per-address limit (20 a minute by default): both read with the same "
        "slip parser and team matcher. " + _NOTE
    ),
    # F01's per-address bucket: the parser and team matcher are the costly part of both.
    dependencies=[*_FLAGS, Depends(rate_limit("check_my_bet"))],
    responses={
        422: {"model": ErrorResponse, "description": "The body or the slip cannot be read"},
        **RATE_LIMIT_RESPONSE,
    },
)
def propose_onboarding(
    body: OnboardingProposalIn,
    user: CurrentUserDep,
    access: OnboardingAccessDep,
    prov: ProvBuildDep,
    provider: ProviderDep,
    db: DbDep,
    now: NowDep,
    request: Request,
) -> OnboardingProposalOut:
    with user_exclusive(request, "onboarding_proposal", user.id):
        return checked(prov, proposal.build(db, provider, prov, user.id, body, now))


@router.post(
    "/me/onboarding/confirm",
    response_model=OnboardingConfirmOut,
    operation_id="confirm_onboarding",
    summary="Save the settings, sportsbooks and teams you chose",
    description=(
        "Writes only what the body carries, in one transaction: the profile fields sent "
        "(`state`, `unit_size`), the sportsbooks in `books_add` added to those already "
        "held (books are added, never removed: a stored book the data provider no longer "
        "lists stays stored and counts toward the 20), and the teams in `watchlist` "
        "followed. "
        "Everything is checked before anything is written, and a confirm that fails "
        "saves nothing. Sending the same body again changes nothing. " + _NOTE
    ),
    dependencies=[*_FLAGS, Depends(user_rate_limit("writes"))],
    responses={
        **NOT_FOUND_RESPONSE,
        409: {"model": ErrorResponse, "description": "The watchlist would be over its limit"},
        422: {"model": ErrorResponse, "description": "Nothing to confirm, or a value refused"},
        **RATE_LIMIT_RESPONSE,
    },
)
def confirm_onboarding(
    body: OnboardingConfirmIn,
    user: CurrentUserDep,
    access: OnboardingAccessDep,
    db: DbDep,
    board: BoardDep,
    now: NowDep,
    settings: SettingsDep,
    request: Request,
) -> OnboardingConfirmOut:
    # The profile in the answer is the one P0.4's routes answer with (F06's dollar_view
    # field while its flag is on, F08's Clear Mode only while it is allowed).
    dollar_view_flag = is_enabled(db, DOLLAR_VIEW_FLAG, settings)
    clear = clear_mode_once(db, user, now, settings)
    try:
        return service.confirm(
            db,
            request,
            board,
            user.id,
            body,
            now,
            dollar_view_flag=dollar_view_flag,
            clear_allowed=allowed_of(clear),
        )
    except ProfileOwnerMissing:
        # The account was deleted while this request was running; nothing was committed.
        raise _account_gone() from None
