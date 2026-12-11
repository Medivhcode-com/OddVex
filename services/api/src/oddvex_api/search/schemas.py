"""Request and response models of market search. No field is a number, and no field holds
a price, a line or a probability (P0.6's OpenAPI walker keeps it so)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

#: The longest phrase the safeguards read, as in the assistant. Matching reads at most
#: ``resolver.MAX_MATCH_CHARACTERS`` normalised characters of it.
MAX_QUERY_CHARACTERS = 500
MAX_ID_CHARACTERS = 80

SearchStatus = Literal["resolved", "choose", "not_carried", "unclear", "no_match", "support"]
SearchReason = Literal[
    "player_market",
    "event_market",
    "entity",
    "event",
    "market",
    "part_of_game",
    "team_total",
    "futures",
    "alternate_lines",
    "parlay",
    "other_market",
    "prop_not_carried",
    "game_market_needs_team",
    "prop_needs_player",
    "market_not_offered",
    "no_markets",
    "unrecognised_words",
    "date_words",
    "certainty",
    "no_entity",
    "no_player_on_team",
    "not_in_league",
    "no_game",
    "too_many_teams",
    "crisis",
    "distress",
    "underage",
]
SpanKind = Literal[
    "player",
    "team",
    "entity",
    "league",
    "market",
    "not_carried",
    "opponent",
    "date",
    "filler",
    "number",
]

PinId = Annotated[str, StringConstraints(min_length=1, max_length=MAX_ID_CHARACTERS)]


class SearchRefineOut(BaseModel):
    """The complete set of choices to send back with the same phrase."""

    player_id: str | None = None
    team_id: list[str] = Field(default_factory=list)
    event_id: str | None = None


class SearchQueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str = Field(
        min_length=1,
        max_length=MAX_QUERY_CHARACTERS,
        description=(
            "The phrase, for example a player or a team and a market. All of it is read by "
            "the responsible-gambling checks; matching reads at most 80 characters of its "
            "normal form."
        ),
    )
    player_id: PinId | None = Field(default=None, description="A choice made earlier (refine).")
    team_id: list[PinId] = Field(
        default_factory=list,
        max_length=2,
        description="Up to two team choices made earlier (refine).",
    )
    event_id: PinId | None = Field(default=None, description="A game chosen earlier (refine).")


class SearchSpanOut(BaseModel):
    text: str = Field(description="The words, in their normal form.")
    kind: SpanKind = Field(description="What they were read as. entity: a player and a team.")


class SearchPlayerOut(BaseModel):
    id: str
    name: str
    team: str
    league: str
    position: str


class SearchEventOut(BaseModel):
    id: str
    league: str
    home_team: str
    away_team: str
    start_time: datetime
    status: str


class SearchTargetOut(BaseModel):
    kind: Literal["player_market", "event_market"]
    market: str
    market_label: str
    href: str = Field(
        description=(
            "The web page that opens the market: /app/props/{player_id}?market={key} or "
            "/app/games/{event_id}?market={key}. Never holds the user's words."
        )
    )
    player: SearchPlayerOut | None = None
    event: SearchEventOut | None = None


class SearchChoiceOut(BaseModel):
    label: str
    detail: str = Field(description="How this choice differs from the others.")
    start_time: datetime | None = Field(default=None, description="Set for a game choice.")
    refine: SearchRefineOut
    target: SearchTargetOut | None = Field(
        default=None,
        description="Set when this choice settles everything: the market to open.",
    )


class SearchResultOut(BaseModel):
    status: SearchStatus
    reason: SearchReason
    explanation: str
    recognised: list[SearchSpanOut]
    unrecognised: list[str]
    target: SearchTargetOut | None = Field(default=None, description="Set iff resolved.")
    choices: list[SearchChoiceOut] = Field(description="Non-empty iff choose.")
    truncated: bool = Field(description="True when more choices exist than are listed.")
