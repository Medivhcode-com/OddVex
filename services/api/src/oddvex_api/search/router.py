"""``POST /v1/search/markets``: plain-English market search (F13), behind ``market_search``.

The phrase travels in the request body, never in a URL, because free text can hold a
crisis disclosure (OQ-114). The route changes nothing and logs nothing about the phrase.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..deps import NowDep, ProviderDep
from ..entitlements.service import EntitlementsDep
from ..errors import ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ErrorResponse
from ..flags.service import require_flag
from ..ratelimit import rate_limit
from .resolver import Catalogue, Pins, resolve
from .schemas import SearchQueryIn, SearchResultOut

router = APIRouter(prefix="/search", tags=["search"])

FEATURE = "market_search"


@router.post(
    "/markets",
    response_model=SearchResultOut,
    operation_id="search_markets",
    summary="Find the market a plain-English phrase names",
    description=(
        "Reads a phrase such as `Evander Tidewell rebounds` and answers with the market's "
        "page (`resolved`), the choices to pick from with a line saying how they differ "
        "(`choose`), or why it cannot (`not_carried`, `unclear`, `no_match`). No language "
        "model, no fuzzy or prefix matching and no guessing: a word it does not know stops "
        "the search, a name shared by several players or teams asks unless the rest of the "
        "phrase leaves one, and a market word never narrows the players or the games. A "
        "team named after vs, at or against is read as the opponent, never as the team "
        "named before it. The answer holds no price, line or other number.\n\n"
        "The phrase goes in the body so that it is never in a URL. All of it (up to 500 "
        "characters) is first checked against the assistant's fixed patterns for crisis "
        "or self-harm language, distress about gambling and a user who says they are under "
        "21; such a phrase gets status `support` and the same fixed help reply as the "
        "assistant, with nothing looked up. Matching then reads at most 80 characters of "
        "the phrase's normal form. To follow a choice, send the same `q` with the choice's "
        "`refine` values. Behind the `market_search` flag (off by default)."
    ),
    dependencies=[Depends(require_flag(FEATURE)), Depends(rate_limit("market_search"))],
    responses={
        401: {"model": ErrorResponse, "description": "A token was sent but is invalid"},
        403: {"model": ErrorResponse, "description": "The plan does not include search"},
        404: {"model": ErrorResponse, "description": "The market_search flag is off"},
        **ERROR_RESPONSES,
        **RATE_LIMIT_RESPONSE,
    },
)
def search_markets(
    body: SearchQueryIn, ent: EntitlementsDep, provider: ProviderDep, now: NowDep
) -> SearchResultOut:
    if not ent.check(FEATURE).enabled:
        ent.require(FEATURE)  # 401 for a visitor, 403 plan_required for an account
    catalogue = Catalogue(
        players=provider.list_players,
        teams=provider.list_teams,
        leagues=provider.list_leagues,
        events=provider.list_events,
    )
    pins = Pins(player_id=body.player_id, team_id=tuple(body.team_id), event_id=body.event_id)
    return resolve(body.q, pins, catalogue, now.date(), signed_in=ent.signed_in)
