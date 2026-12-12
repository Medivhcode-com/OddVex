"""Request and response bodies of Import-First Setup (F14).

No field of these answers holds a price or a market field (P0.6's walker agrees, tested);
the one calculated number is the proposed unit size, whose carrier is
:class:`UnitSizeProposalOut` (P0.2).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..api.schemas import DataMode
from ..checkbet.parser import MAX_TEXT_CHARS
from ..checkbet.schemas import control_characters
from ..profile.catalog import MAX_BOOKS_HELD, MAX_UNIT_SIZE, StateCode
from ..profile.schemas import BookKey, ProfileSettingsOut
from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects

#: The most teams one proposal lists and one confirm accepts.
MAX_PROPOSED_TEAMS = 10
#: The most unmatched sportsbook names one proposal lists.
MAX_UNMATCHED_SPORTSBOOKS = 5

_TALLY = number("tally", reason="A count of the user's bets or of proposals.")
_UNIT = number("derived", "onboarding.unit_size")


def _no_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


# ------------------------------------------------------------------ the proposal
class OnboardingProposalIn(BaseModel):
    """Where the proposals come from: the user's recent bets (after a sportsbook account
    was connected and imported) or one pasted bet slip, which is read once and not kept."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["bets", "slip"] = Field(
        description=(
            "`bets`: the user's 100 most recent bets in the tracker. `slip`: the bet slip "
            "in `text`."
        )
    )
    text: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_TEXT_CHARS,
        description=(
            "Only with `source` `slip`: one bet slip as text, one leg per line, read as Check "
            "My Bet reads it (at most 40 lines of 200 characters). Not stored, not logged."
        ),
    )

    @field_validator("text")
    @classmethod
    def _no_controls(cls, value: str | None) -> str | None:
        if value is not None and control_characters(value):
            raise ValueError("control characters are not accepted")
        return value

    @model_validator(mode="after")
    def _text_only_for_a_slip(self) -> OnboardingProposalIn:
        if (self.source == "slip") != (self.text is not None):
            raise ValueError("send `text` with source `slip`, and only then")
        return self


class StateProposalOut(BaseModel):
    current: StateCode = Field(
        description="The state stored in the profile, `unknown` when none is set."
    )
    suggested: StateCode | None = Field(
        description="Always null: nothing in a bet says where it was placed."
    )
    reason: Literal["not_derivable"]
    reason_text: str


class BookProposalOut(BaseModel):
    """A sportsbook of the data provider named by the bets, not yet in the profile."""

    model_config = {"json_schema_extra": subjects("key")}

    key: str
    name: str
    bets: int = Field(json_schema_extra=_TALLY)


class UnmatchedSportsbookOut(BaseModel):
    """A sportsbook name from the bets that is not one of the data provider's sportsbooks."""

    model_config = {"json_schema_extra": subjects("name")}

    name: str = Field(description="The first spelling seen.")
    bets: int = Field(json_schema_extra=_TALLY)


class TeamProposalOut(BaseModel):
    """A team named by the bets, not yet followed."""

    model_config = {"json_schema_extra": subjects("team_id")}

    team_id: str
    name: str
    league: str
    bets: int = Field(
        json_schema_extra=_TALLY, description="How many of the bets counted name the team."
    )


class UnitSizeProposalOut(CarrierModel):
    """The proposed unit size: the user's usual stake, from the stakes of the bets counted."""

    model_config = {"json_schema_extra": subjects(reason="One proposal per answer.")}

    amount: float | None = Field(
        json_schema_extra=_UNIT,
        description="US dollars. Null when no stake was counted or the median is out of range.",
    )
    sample_size: int = Field(json_schema_extra=_UNIT, description="How many stakes were counted.")
    reason: Literal["no_stakes", "out_of_range"] | None
    bets_from: datetime | None = Field(
        description="When the oldest bet counted was placed. Null for a slip."
    )
    bets_to: datetime | None = Field(
        description="When the newest bet counted was placed. Null for a slip."
    )
    method: str
    provenance: ProvenanceOut | None = None


class OnboardingProposalOut(BaseModel):
    """Proposals for the user to confirm. Nothing is stored by this answer."""

    model_config = {"json_schema_extra": subjects(reason="One proposal per answer.")}

    data_mode: DataMode
    as_of: datetime
    source: Literal["bets", "slip"]
    bets_considered: int = Field(json_schema_extra=_TALLY)
    state: StateProposalOut
    books: list[BookProposalOut]
    books_already_held: int = Field(json_schema_extra=_TALLY)
    books_more: int = Field(json_schema_extra=_TALLY)
    unmatched_sportsbooks: list[UnmatchedSportsbookOut]
    teams: list[TeamProposalOut]
    teams_already_watched: int = Field(json_schema_extra=_TALLY)
    teams_more: int = Field(json_schema_extra=_TALLY)
    unit_size: UnitSizeProposalOut


# ------------------------------------------------------------------ the confirm
class OnboardingProfileIn(BaseModel):
    """The profile fields to store; only those sent change."""

    model_config = ConfigDict(extra="forbid")

    state: StateCode = Field(
        default="unknown",
        description="A US state code, or `unknown`. Not checked against the user's location.",
        json_schema_extra=_no_default,
    )
    unit_size: float | None = Field(
        default=None,
        gt=0,
        le=MAX_UNIT_SIZE,
        strict=True,
        description=(
            "US dollars in whole cents, stored exactly as sent. Null clears it. An amount "
            "with more than two decimals (a fraction of a cent) is a 422 `invalid_unit_size`, "
            "never rounded."
        ),
    )

    def sent(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in sorted(self.model_fields_set)}


class WatchTeamIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["team"]
    ref_id: str = Field(min_length=1, max_length=64, description="A team id of the data routes.")


class OnboardingConfirmIn(BaseModel):
    """Exactly what the user ticked. Only what is sent is stored."""

    model_config = ConfigDict(extra="forbid")

    profile: OnboardingProfileIn | None = None
    books_add: list[BookKey] = Field(
        default_factory=list,
        max_length=MAX_BOOKS_HELD,
        description=(
            "Sportsbook keys to add to the profile's books. Added, never replacing the "
            f"books already held; at most {MAX_BOOKS_HELD} books in all."
        ),
    )
    watchlist: list[WatchTeamIn] = Field(
        default_factory=list,
        max_length=MAX_PROPOSED_TEAMS,
        description=f"Teams to follow, at most {MAX_PROPOSED_TEAMS}.",
    )


class ConfirmedWatchItemOut(BaseModel):
    id: str
    kind: Literal["team"]
    ref_id: str
    label: str
    league: str | None
    created: bool = Field(description="False when the team was already followed.")


class OnboardingConfirmOut(BaseModel):
    profile: ProfileSettingsOut = Field(
        description="The profile as `GET /v1/me/profile` answers it after the confirm."
    )
    watchlist: list[ConfirmedWatchItemOut]
