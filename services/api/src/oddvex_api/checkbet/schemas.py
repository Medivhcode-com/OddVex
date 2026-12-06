"""Request and response models of Check My Bet (F01)."""

from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from ..schemas import DataMode, PriceOut, SportsbookRef
from .parser import MAX_TEXT_CHARS

#: The most base64 characters an image may have, and the most bytes it may decode to.
MAX_IMAGE_BASE64_CHARS = 60_000
MAX_IMAGE_BYTES = 45_000

LegStatus = Literal["priced", "cannot_price"]
LegReason = Literal[
    "two_prices",
    "market_not_supported",
    "ambiguous_team",
    "unparsed",
    "needs_both_teams",
    "no_team_found",
    "no_market",
    "no_selection",
    "no_event_found",
    "ambiguous_event",
    "market_not_offered",
    "event_finished",
    "same_game",
    "same_game_unknown",
    "archive_unavailable",
    "not_captured",
    "archive_gap",
    "archive_pruned",
    "line_not_offered",
    "stale_quotes",
    "no_usable_quote",
    "inconsistent_market",
    "too_few_books",
    "out_of_range",
]
CombinedReason = Literal["leg_cannot_price", "same_game", "out_of_range", "legs_differ"]
LegCostReason = Literal["no_offered_price"]
CombinedCostReason = Literal["no_offered_price", "offered_unclear", "offered_out_of_range"]
YourBooksReason = Literal["books_unknown", "none_at_your_books"]
OfferedSource = Literal["slip_total", "product_of_legs", "unclear"]
DraftMissing = Literal["stake", "sportsbook", "leg_prices", "readable_legs", "all_legs"]

#: Bidirectional controls: they can make the text shown differ from the text read.
_BIDI = frozenset("‪‫‬‭‮⁦⁧⁨⁩")


def control_characters(text: str) -> bool:
    """Whether the text holds a control character other than tab, line feed and carriage
    return, or a bidirectional control. Refused: they cannot be shown, and JSON writes a
    control character as six bytes."""
    return any(
        (unicodedata.category(char) == "Cc" and char not in "\t\n\r") or char in _BIDI
        for char in text
    )


_LEG_METHODS = ("check.leg", "check.unpriced_leg")
_LEG = number("derived", *_LEG_METHODS)
_SLIP = number("derived", "check.slip")
_ECHO_STAKE = number(
    "echo", reason="The stake as written on the slip, returned unchanged so it can be logged."
)


class SlipImageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    data_base64: str = Field(
        min_length=1,
        max_length=MAX_IMAGE_BASE64_CHARS,
        description=(
            "The image, base64 (standard alphabet, padded). It decodes to at most "
            f"{MAX_IMAGE_BYTES:,} bytes, and its first bytes must match the media type."
        ),
    )


class SlipCheckIn(BaseModel):
    """A bet slip as text (one leg per line), or as a small image read into text by the
    slip reader feed. Exactly one of ``text`` and ``image``."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_TEXT_CHARS,
        description=(
            "The slip, one leg per line, for example `Harbor City Tides -3.5 -110`. Lines "
            "may also give the stake (`Stake $20`), the sportsbook (`Book: Northline`) and "
            "a parlay's total price (`Parlay odds +600`). At most 40 lines of 200 "
            "characters; control characters are refused."
        ),
        examples=["Harbor City Tides -3.5 -110\nStake $20\nBook: Northline"],
    )
    image: SlipImageIn | None = None
    placed_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "When the bet was placed, with an offset. Given, every price comes from the "
            "snapshot archive as of that time (flag `snapshot_archive`), never from "
            "today's prices. Absent: the current prices."
        ),
    )

    @field_validator("text")
    @classmethod
    def _no_controls(cls, value: str | None) -> str | None:
        if value is not None and control_characters(value):
            raise ValueError("the text holds a control character")
        return value

    @model_validator(mode="after")
    def _one_source(self) -> SlipCheckIn:
        if (self.text is None) == (self.image is None):
            raise ValueError("give exactly one of text and image")
        return self


class LegMatchOut(BaseModel):
    """The one event, market, outcome and line the leg was matched to."""

    model_config = {"json_schema_extra": subjects("outcome_key")}

    event_id: str
    league: str
    event_label: str = Field(examples=["Ironvale Anvils at Harbor City Tides"])
    start_time: datetime
    market: Literal["moneyline", "spread", "total"]
    outcome_key: Literal["home", "away", "draw", "over", "under"]
    line: float | None = Field(
        description=(
            "Spread: the handicap of the selected side as written on the slip. Total: the "
            "points line. Null for a moneyline."
        ),
        json_schema_extra=_LEG,
    )
    selection: str = Field(examples=["Harbor City Tides -3.5"])


class FairOut(BaseModel):
    model_config = {
        "json_schema_extra": subjects(
            reason="The leg's fair price: its subject is the leg's match."
        )
    }

    probability: float = Field(
        description=(
            "The mean no-vig probability of the outcome over the open, non-stale books "
            "quoting the leg's exact line."
        ),
        json_schema_extra=_LEG,
    )
    books_used: int = Field(description="How many books the mean is over.", json_schema_extra=_LEG)
    price: PriceOut = Field(json_schema_extra=_LEG)


class BookPriceOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook.key")}

    sportsbook: SportsbookRef
    line: float | None = Field(json_schema_extra=number("derived", *_LEG_METHODS))
    price: PriceOut = Field(json_schema_extra=number("derived", *_LEG_METHODS))


class CheckedLegOut(CarrierModel):
    """One leg of the slip: priced, or ``cannot_price`` with the reason."""

    model_config = {
        "json_schema_extra": subjects(
            reason="A leg's numbers refer to its match and sportsbooks, which declare them."
        )
    }

    position: int = Field(
        json_schema_extra=number("identifier", reason="The leg's place on the slip: a label.")
    )
    text: str = Field(description="The leg's line as written (at most 200 characters).")
    status: LegStatus
    reason: LegReason | None = None
    reason_text: str | None = Field(default=None, description="The reason in a plain sentence.")
    match: LegMatchOut | None = None
    offered: PriceOut | None = Field(
        default=None, description="The price on the slip.", json_schema_extra=_LEG
    )
    fair: FairOut | None = None
    best_overall: BookPriceOut | None = None
    best_at_your_books: BookPriceOut | None = None
    your_books_reason: YourBooksReason | None = None
    cost_per_100: float | None = Field(
        default=None,
        description=(
            "What the offered price gives up per $100 staked if the fair probability were "
            "true: 100 x (1 - offered decimal x fair probability). Negative when the offered "
            "price is above the consensus estimate."
        ),
        json_schema_extra=_LEG,
    )
    cost_reason: LegCostReason | None = None
    as_of: datetime = Field(description="The time the leg is priced as of.")
    captured_at: datetime | None = Field(
        default=None, description="Archive pricing: when the prices used were captured."
    )
    stale_after_seconds: int | None = Field(default=None, json_schema_extra=_LEG)
    provenance: ProvenanceOut | None = None


class CombinedFairOut(BaseModel):
    model_config = {
        "json_schema_extra": subjects(reason="The parlay's fair price: its subject is the slip.")
    }

    probability: float = Field(
        description="The product of the legs' fair probabilities.", json_schema_extra=_SLIP
    )
    price: PriceOut = Field(json_schema_extra=_SLIP)
    min_books_used: int = Field(
        description=(
            "The sample size: the fewest sportsbooks behind any leg's fair price (each leg's "
            "`fair.books_used`)."
        ),
        json_schema_extra=_SLIP,
    )
    as_of: datetime = Field(
        description=(
            "The time the combined price is as of: the oldest of its legs' times, each leg's "
            "`captured_at` under archive pricing, else its `as_of`."
        ),
        json_schema_extra=_SLIP,
    )


class CombinedOut(CarrierModel):
    """A parlay's combined price, given only for legs in different games."""

    model_config = {
        "json_schema_extra": subjects(reason="The combined price refers to the whole slip.")
    }

    status: LegStatus
    reason: CombinedReason | None = None
    reason_text: str | None = Field(
        default=None, description="Why there is no combined price, in a plain sentence."
    )
    legs_counted: int = Field(json_schema_extra=_SLIP)
    fair: CombinedFairOut | None = None
    offered: PriceOut | None = Field(default=None, json_schema_extra=_SLIP)
    offered_source: OfferedSource | None = None
    cost_per_100: float | None = Field(default=None, json_schema_extra=_SLIP)
    cost_reason: CombinedCostReason | None = None
    provenance: ProvenanceOut | None = None


class SlipSportsbookOut(BaseModel):
    text: str = Field(description="The sportsbook as written on the slip.")
    ref: SportsbookRef | None = Field(
        default=None, description="The provider's sportsbook, when the text names one."
    )


class BetDraftLegOut(BaseModel):
    selection: str
    market: str
    league: str | None = None
    event_id: str | None = None
    event_label: str | None = None
    line: float | None = Field(
        default=None,
        json_schema_extra=number(
            "echo", reason="The line as written on the slip, returned unchanged to be logged."
        ),
    )
    outcome_key: Literal["home", "away", "draw", "over", "under"] | None = None
    odds: str = Field(description="The leg's price on the slip, American.")
    odds_format: Literal["american"] = "american"


class BetDraftOut(BaseModel):
    """A ``POST /v1/bets`` body: send it unchanged, after filling what
    ``log_draft_missing`` lists."""

    bet_type: Literal["straight", "parlay", "sgp"]
    stake: float | None = Field(default=None, json_schema_extra=_ECHO_STAKE)
    sportsbook: str | None = None
    placed_at: datetime | None = None
    odds: str | None = Field(default=None, description="The parlay's total price on the slip.")
    odds_format: Literal["american"] = "american"
    legs: list[BetDraftLegOut]


class SlipCheckOut(BaseModel):
    data_mode: DataMode
    source: Literal["text", "image"]
    recognized_text: str | None = Field(
        default=None, description="The text read from the image, when one was sent."
    )
    pricing: Literal["current", "archive"]
    priced_as_of: datetime
    books: list[str] = Field(description="Your sportsbooks' keys, used for the best price.")
    books_source: Literal["query", "profile", "bets", "none"]
    legs: list[CheckedLegOut]
    combined: CombinedOut | None = Field(
        default=None,
        description=(
            "Null for a single leg, unless the slip says it is a parlay or states a leg count."
        ),
    )
    stake: float | None = Field(default=None, json_schema_extra=_ECHO_STAKE)
    sportsbook: SlipSportsbookOut | None = None
    ignored_lines: list[str] = Field(
        description=(
            "Lines read as clearly not a leg (a header, a payout line, a line with no "
            "letter or digit, or an odds line without a parlay word beside a single leg "
            "that has no price of its own, whose price is then used for nothing), as "
            "written, in slip order. Every other line is a leg, a stake, a sportsbook or a "
            "total."
        )
    )
    log_draft: BetDraftOut | None = None
    log_draft_missing: list[DraftMissing]
    method: str
    caveat: str
