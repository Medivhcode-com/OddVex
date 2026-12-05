"""``POST /v1/check-my-bet`` (F01). Additive; behind the ``check_my_bet`` flag.

Dependencies run in this order: the flag (404 ``feature_disabled`` to everyone while it is
off, before sign-in and before the body's fields are checked), the per-address rate limit,
sign-in (401), the provenance parameter and the viewer's Quiet Mode verdict (P0.2, P0.6),
and the entitlement (P0.3). The route then refuses a suppressed viewer (409) before
anything is read, parsed or counted, and a capped caller with no check left (403) with one
primary-key read, before any work. A use is taken only once the answer has been built and
has passed the provenance boundary check, and the answer is returned only if the use was
taken.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ..archive.view import ArchiveBusy
from ..deps import CurrentUserDep, DbDep, SettingsDep
from ..entitlements import uses
from ..entitlements.service import Access, allowance_reached, require_entitlement
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ApiError, ErrorResponse
from ..flags.service import require_flag
from ..provenance.deps import ProvBoardDep, checked
from ..ratelimit import rate_limit
from . import service
from .schemas import SlipCheckIn, SlipCheckOut

FLAG = "check_my_bet"

router = APIRouter(tags=["check-my-bet"])

#: Built once, at import: the route's annotations are read when it is first matched, and
#: the catalog must be looked up against the shipped catalog, not whatever is current then.
CheckAccessDep = Annotated[Access, Depends(require_entitlement(service.FEATURE))]

_RESPONSES: dict[int | str, dict[str, Any]] = {
    **AUTH_ERROR_RESPONSES,
    403: {"model": ErrorResponse, "description": "No check left today on your plan"},
    404: {"model": ErrorResponse, "description": "The feature is switched off"},
    409: {"model": ErrorResponse, "description": "Quiet Mode is on for this account"},
    **RATE_LIMIT_RESPONSE,
    503: {
        "model": ErrorResponse,
        "description": "The archive is being pruned (with `placed_at`); try again",
    },
}


def _no_check_left(access: Access, window: Any) -> ApiError:
    error = allowance_reached(access)
    error.details = {
        **(error.details or {}),
        "resets_at": uses.resets_at(window).isoformat().replace("+00:00", "Z"),
    }
    return error


@router.post(
    "/check-my-bet",
    response_model=SlipCheckOut,
    operation_id="check_bet_slip",
    summary="Check a bet slip: fair price, best price and cost per $100 of each leg",
    description=(
        "Send a bet slip as text (one leg per line) or as a small image. Each leg is "
        "matched to one event, market, outcome and line, or answered `cannot_price` with "
        "the reason: any doubt about the match gives `cannot_price`, never a price, and a "
        "word the slip grammar does not know is a doubt, not something to skip. A "
        "priced leg shows its fair price (the mean no-vig probability of at least 3 open, "
        "up-to-date books quoting the same line), the best price overall and at your books, "
        "and the cost of the offered price per $100. Legs from the same game answer "
        "`cannot_price` (`same_game`), as does every matched leg of a slip in which another "
        "leg's game cannot be worked out (`same_game_unknown`), and so does the combined "
        "price. With `placed_at`, "
        "prices come only from the snapshot archive as of that time. `log_draft` is a "
        "`POST /v1/bets` body for logging the bet to your tracker. Behind the "
        "`check_my_bet` flag; the free plan's daily checks are counted only while "
        "`premium_gating` is on."
    ),
    dependencies=[Depends(require_flag(FLAG)), Depends(rate_limit("check_my_bet"))],
    responses=_RESPONSES,
)
def check_bet_slip(
    body: SlipCheckIn,
    user: CurrentUserDep,
    board: ProvBoardDep,
    access: CheckAccessDep,
    db: DbDep,
    settings: SettingsDep,
    books: Annotated[
        str | None,
        Query(
            max_length=1000,
            description="Comma-separated sportsbook keys, at most 20, such as `northline,summit`.",
        ),
    ] = None,
) -> SlipCheckOut:
    board.refuse_if_suppressed()
    window = uses.day_window(board.now)
    if access.limit is not None and uses.exhausted(
        db, user.id, service.FEATURE, access.limit, window
    ):
        raise _no_check_left(access, window)
    try:
        result = service.check_slip(db, settings, board, user.id, body, books)
    except ArchiveBusy:
        raise ApiError(
            503,
            "archive_busy",
            "The archive is being pruned. Try again in a moment.",
            headers={"Retry-After": "5"},
        ) from None
    checked(board.prov, result)
    if access.limit is not None:
        if not uses.take(db, user.id, service.FEATURE, access.limit, window):
            db.rollback()
            raise _no_check_left(access, window)
        db.commit()
    return result
