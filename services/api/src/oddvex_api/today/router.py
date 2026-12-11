"""The Today route (F04): ``GET /v1/me/today``, behind the ``today`` flag."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ..deps import BoardDep, CurrentUserDep, DbDep, NowDep, ViewerDep
from ..entitlements.service import EntitlementsDep
from ..errors import AUTH_ERROR_RESPONSES, ErrorResponse
from ..flags.service import require_flag
from . import copy, rules
from .schemas import RULES_VERSION, TodayMoreOut, TodayOut, TodayRefreshOut

FLAG = "today"
#: The entitlement of the paid part: the screen refreshing itself while on screen.
LIVE_REFRESH = "today.live_refresh"

_FLAG_OFF: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "The feature flag is off"}
}

router = APIRouter(tags=["today"], responses={**AUTH_ERROR_RESPONSES, **_FLAG_OFF})


@router.get(
    "/me/today",
    response_model=TodayOut,
    operation_id="get_today",
    summary="Today: what needs a look, in at most ten cards",
    description=(
        "Cards built by fixed rules, in this order, each with its own cap: open bets that "
        "need a look (3: ready to settle, needing your result, a game the provider no "
        "longer lists, or a bet OddVex cannot grade that has been open more than 24 hours "
        "with no game still to play), your open bets (1), the weekly staking reminder "
        "reached (1), followed games live or starting within 12 hours (2), price and "
        "line-move alerts reached in the last 24 hours (2), and the game or player you "
        "last opened (1, from `research`). Matches beyond a cap are counted in `more`. "
        "`message` says so plainly when nothing needs attention. Read-only: nothing is "
        "settled or stored. `refresh` says whether this account's plan includes live "
        "refresh. Behind the `today` flag."
    ),
    dependencies=[Depends(require_flag(FLAG))],
)
def get_today(
    user: CurrentUserDep,
    db: DbDep,
    now: NowDep,
    viewer: ViewerDep,
    board: BoardDep,
    ent: EntitlementsDep,
    research: Annotated[
        str | None,
        Query(
            max_length=80,
            description=(
                "The game or player last opened on this device, as `event:<id>` or "
                "`player:<id>`. Anything else, or an id the data provider does not know, "
                "makes no card. Not stored."
            ),
        ),
    ] = None,
) -> TodayOut:
    ctx = rules.Context(db=db, user_id=user.id, now=now, board=board, research=research)
    cards, more = rules.run(ctx, viewer)
    attention = rules.needs_attention(cards)
    live = ent.check(LIVE_REFRESH).enabled
    return TodayOut(
        as_of=now,
        rules=RULES_VERSION,
        needs_attention=attention,
        message=None if attention else copy.NOTHING_NEEDS_ATTENTION,
        cards=cards,
        more=TodayMoreOut(**more),
        refresh=TodayRefreshOut(
            live=live, interval_seconds=rules.LIVE_REFRESH_SECONDS if live else None
        ),
    )
