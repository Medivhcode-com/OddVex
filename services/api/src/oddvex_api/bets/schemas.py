"""Request and response models for the bet tracker."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    model_serializer,
    model_validator,
)

from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from ..schemas import DollarsOut, OddsFormatIn, OddsValue, PriceOut, dollars_field

BetType = Literal["straight", "parlay", "sgp", "future"]
BetStatus = Literal["pending", "settled"]
BetResult = Literal["won", "lost", "push", "void", "half_won", "half_lost", "cashout"]
LegResult = Literal["won", "lost", "push", "void", "half_won", "half_lost"]
BetSource = Literal["manual", "sync"]
BetStatusFilter = Literal[
    "pending", "settled", "won", "lost", "push", "void", "half_won", "half_lost", "cashout"
]

OutcomeKey = Literal["home", "away", "draw", "over", "under"]
SettledBy = Literal["user", "auto"]
BetSort = Literal["placed_at", "-placed_at", "stake", "-stake", "profit", "-profit"]
AutoSettleSkipReason = Literal[
    "not_gradeable", "event_not_final", "event_unavailable", "manual_result_required"
]

MAX_STAKE = 1_000_000


def _recordable(value: datetime) -> datetime:
    """Times are stored in UTC. One within hours of the first or last day of the
    calendar can fall outside it once converted, which is refused here."""
    try:
        value.astimezone(UTC)
    except (OverflowError, ValueError) as exc:
        raise ValueError("this date and time cannot be recorded: it is out of range") from exc
    return value


#: A time with a UTC offset that is still inside the calendar when converted to UTC.
Moment = Annotated[AwareDatetime, AfterValidator(_recordable)]
#: Shape of ``client_request_id``: 8 to 64 letters, digits, ``_`` or ``-``.
CLIENT_REQUEST_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class BetLegIn(BaseModel):
    selection: str = Field(min_length=1, max_length=200, examples=["Harbor City Tides -3.5"])
    market: str = Field(min_length=1, max_length=40, examples=["spread"])
    league: str | None = Field(default=None, max_length=32, examples=["nba"])
    event_id: str | None = Field(default=None, max_length=64)
    event_label: str | None = Field(default=None, max_length=200)
    line: float | None = Field(
        default=None,
        ge=-100000,
        le=100000,
        description=(
            "Spread: the handicap of the selected side (home -3.5 is `-3.5`, the away side "
            "of that market is `+3.5`). Total: the points line."
        ),
    )
    outcome_key: OutcomeKey | None = Field(
        default=None,
        description=(
            "Structured selection. With `event_id`, a `market` of moneyline, spread or total "
            "and (for spread and total) `line`, the leg can be graded automatically from the "
            "final score. moneyline: home, away, or draw where the league has a 3-way "
            "market. spread: home or away. total: over or under."
        ),
    )
    odds: OddsValue = Field(examples=[-110, "+150", 2.5, "5/2"])
    odds_format: OddsFormatIn = "american"
    closing_odds: OddsValue | None = Field(
        default=None, description="Closing price of the same selection, in `odds_format`."
    )
    closing_opposite_odds: OddsValue | None = Field(
        default=None, description="Closing price of the other side (enables no-vig CLV)."
    )


def _check_leg_count(bet_type: str, count: int) -> None:
    if bet_type in ("straight", "future") and count != 1:
        raise ValueError(f"a {bet_type} bet has exactly one leg")
    if bet_type in ("parlay", "sgp") and count < 2:
        raise ValueError(f"a {bet_type} bet needs at least two legs")


class BetCreate(BaseModel):
    bet_type: BetType = "straight"
    legs: list[BetLegIn] = Field(min_length=1, max_length=20)
    stake: float = Field(
        gt=0,
        le=MAX_STAKE,
        description="Rounded to cents. A stake that rounds to 0.00 is refused with 422.",
    )
    sportsbook: str = Field(min_length=1, max_length=80)
    placed_at: Moment | None = Field(default=None, description="Defaults to now.")
    notes: str | None = Field(default=None, max_length=2000)
    odds: OddsValue | None = Field(
        default=None,
        description=(
            "Optional price for the whole bet, for when the book's price differs from the "
            "product of the legs (typical for same-game parlays)."
        ),
    )
    odds_format: OddsFormatIn = "american"
    client_request_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
        pattern=CLIENT_REQUEST_ID_PATTERN,
        description=(
            "Optional id chosen by the client for this one create, 8 to 64 characters "
            "from `A-Z a-z 0-9 _ -` (a UUID fits). Send the same id when retrying a "
            "create whose answer was lost: the bet stored the first time is returned "
            "with status 200 and nothing is stored twice."
        ),
        examples=["3f0c1f0a-6c1d-4f6e-9a55-2f1d7e0b9c11"],
    )

    @model_validator(mode="after")
    def _legs_match_type(self) -> BetCreate:
        _check_leg_count(self.bet_type, len(self.legs))
        return self


class LegClosingOddsIn(BaseModel):
    leg_id: str
    closing_odds: OddsValue
    closing_opposite_odds: OddsValue | None = None
    odds_format: OddsFormatIn = "american"


class BetUpdate(BaseModel):
    """Partial update. Stake, legs, odds and bet type can only change while the bet is pending."""

    bet_type: BetType | None = None
    legs: list[BetLegIn] | None = Field(default=None, min_length=1, max_length=20)
    stake: float | None = Field(
        default=None,
        gt=0,
        le=MAX_STAKE,
        description="Rounded to cents. A stake that rounds to 0.00 is refused with 422.",
    )
    sportsbook: str | None = Field(default=None, min_length=1, max_length=80)
    placed_at: Moment | None = None
    notes: str | None = Field(default=None, max_length=2000)
    odds: OddsValue | None = None
    odds_format: OddsFormatIn = "american"
    closing_odds: list[LegClosingOddsIn] | None = Field(
        default=None, description="Record closing prices on existing legs (allowed any time)."
    )


class LegResultIn(BaseModel):
    leg_id: str
    result: LegResult


class BetSettleRequest(BaseModel):
    result: BetResult | None = Field(
        default=None,
        description="Required unless `leg_results` grades every leg of a multi-leg bet.",
    )
    cashout_amount: float | None = Field(
        default=None, ge=0, le=100_000_000, description="Amount returned. Required for cashout."
    )
    leg_results: list[LegResultIn] | None = Field(
        default=None,
        description=(
            "Per-leg results. For a parlay priced from its legs the bet result and payout are "
            "derived from them (pushed and void legs drop out)."
        ),
    )
    settled_at: Moment | None = Field(default=None, description="Defaults to now.")

    @model_validator(mode="after")
    def _needs_something(self) -> BetSettleRequest:
        if self.result is None and not self.leg_results:
            raise ValueError("provide a result or leg_results")
        if self.result == "cashout" and self.cashout_amount is None:
            raise ValueError("cashout_amount is required when result is cashout")
        return self


_ENTERED = number("entered", "tracker.entered")


class BetLegOut(BaseModel):
    model_config = {"json_schema_extra": subjects("position")}

    id: str
    position: int = Field(
        json_schema_extra=number("identifier", reason="The leg's place in the bet: a label.")
    )
    selection: str
    market: str
    league: str | None = None
    event_id: str | None = None
    event_label: str | None = None
    line: float | None = Field(default=None, json_schema_extra=_ENTERED)
    price: PriceOut = Field(json_schema_extra=_ENTERED)
    closing_price: PriceOut | None = Field(default=None, json_schema_extra=_ENTERED)
    clv: float | None = Field(
        default=None,
        description="decimal_taken / decimal_closing - 1, as a fraction.",
        json_schema_extra=number("derived", "tracker.leg_clv"),
    )
    result: LegResult | None = None
    outcome_key: OutcomeKey | None = None
    gradeable: bool = Field(
        default=False,
        description="True when the leg has event_id, a gradeable market, outcome_key and line.",
    )
    dollars: DollarsOut | None = dollars_field("price", "dollars.bet_legs")
    closing_price_dollars: DollarsOut | None = dollars_field("closing_price", "dollars.bet_legs")


_SHOWN = number("derived", "tracker.shown_price", stored=True)
_POTENTIAL = number("derived", "tracker.potential", stored=True)
_MONEY = number("derived", "tracker.shown_money", "tracker.unsettled", stored=True)


class BetOut(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One bet.")}

    id: str
    bet_type: BetType
    status: BetStatus
    result: BetResult | None = None
    sport: str = Field(description='League shared by every leg, "multi", or "unknown".')
    sportsbook: str
    stake: float = Field(json_schema_extra=_ENTERED)
    combined_price: PriceOut = Field(json_schema_extra=_SHOWN)
    combined_price_dollars: DollarsOut | None = dollars_field(
        "combined_price", "dollars.bet_price", stored=True
    )
    combined_decimal_odds: float = Field(json_schema_extra=_SHOWN)
    odds_source: Literal["legs", "override"] = Field(
        description="legs: product of the leg prices. override: a price supplied for the bet."
    )
    potential_payout: float = Field(
        description="Stake x combined decimal odds.", json_schema_extra=_POTENTIAL
    )
    potential_profit: float = Field(json_schema_extra=_POTENTIAL)
    payout: float | None = Field(
        default=None, description="Amount returned once settled.", json_schema_extra=_MONEY
    )
    profit: float | None = Field(default=None, json_schema_extra=_MONEY)
    clv: float | None = Field(
        default=None,
        description="Closing line value as a fraction; null unless every leg has a closing price.",
        json_schema_extra=number("derived", "tracker.bet_clv"),
    )
    notes: str | None = None
    placed_at: datetime
    settled_at: datetime | None = None
    settled_by: SettledBy | None = Field(
        default=None,
        description=(
            "user: settled by hand. auto: graded from final scores by auto-settle. Null "
            "while pending and for bets that were imported already settled."
        ),
    )
    source: BetSource
    sync_connection_id: str | None = None
    external_bet_id: str | None = None
    legs: list[BetLegOut]
    created_at: datetime
    updated_at: datetime
    tag_ids: list[str] | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description=(
            "The ids of your tags on this bet, in tag name order. Sent only by `GET "
            "/v1/bets` with `include_tags=true` while bet tags are on; absent otherwise."
        ),
    )
    provenance: ProvenanceOut | None = None


class StoredRecordsOut(BaseModel):
    """The records stored with a bet's numbers (P0.2), copied verbatim from its row."""

    price: dict[str, Any] | None = Field(
        default=None, description="How the price was computed from the legs, and when."
    )
    settle: dict[str, Any] | None = Field(
        default=None, description="How the payout and profit were computed, and when."
    )


class ExportedBetOut(BetOut):
    """A bet in the account export. ``stored_records`` is present only for a bet with a
    stored record, so a bet without one is exported exactly as before P0.2."""

    stored_records: StoredRecordsOut | None = None

    @model_serializer(mode="wrap")
    def _leave_out_absent_members(self, handler):  # type: ignore[no-untyped-def]  # no annotation: keeps the schema typed
        data = handler(self)
        for key in ("provenance", "stored_records", "tag_ids"):
            if data.get(key, 0) is None:
                del data[key]
        return data


class AutoSettleSkipOut(BaseModel):
    bet_id: str
    reason: AutoSettleSkipReason = Field(
        description=(
            "not_gradeable: a leg has no structured selection. event_not_final: a leg's "
            "event has not finished. event_unavailable: the data provider no longer has a "
            "leg's event. manual_result_required: the bet carries its own price and a leg "
            "pushed, so the payout cannot be derived."
        )
    )


class AutoSettleOut(BaseModel):
    checked: int = Field(
        description="Pending bets examined.",
        json_schema_extra=number("tally", reason="A count of the rows examined; no rule."),
    )
    settled: list[BetOut]
    skipped: list[AutoSettleSkipOut]
    has_more: bool = Field(
        default=False,
        description=(
            "Present, and true, only when the call stopped at the most bets one call "
            "settles (200) and pending bets were left unexamined: call again to "
            "continue. Left out of the response otherwise, so read a missing value as "
            "false."
        ),
    )


_SUMMARY = number("derived", "tracker.summary")


class BetTotalsOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One set of totals.")}

    staked: float = Field(
        description="Total staked on settled bets, void bets excluded.", json_schema_extra=_SUMMARY
    )
    profit: float = Field(json_schema_extra=_SUMMARY)
    roi: float | None = Field(
        default=None, description="profit / staked, as a fraction.", json_schema_extra=_SUMMARY
    )
    wins: int = Field(
        description="Settled bets with a positive profit.", json_schema_extra=_SUMMARY
    )
    losses: int = Field(
        description="Settled bets with a negative profit.", json_schema_extra=_SUMMARY
    )
    pushes: int = Field(
        description="Settled bets with zero profit (pushes and voids).", json_schema_extra=_SUMMARY
    )
    pending_count: int = Field(json_schema_extra=_SUMMARY)
    pending_exposure: float = Field(
        description="Total stake on pending bets.", json_schema_extra=_SUMMARY
    )
    avg_clv: float | None = Field(
        default=None,
        description="Mean CLV (fraction) over bets that have closing prices.",
        json_schema_extra=_SUMMARY,
    )
    clv_sample: int = Field(description="Bets included in avg_clv.", json_schema_extra=_SUMMARY)
    settled_count: int = Field(json_schema_extra=_SUMMARY)


class BreakdownRowOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key")}

    key: str
    bets: int = Field(json_schema_extra=_SUMMARY)
    staked: float = Field(json_schema_extra=_SUMMARY)
    profit: float = Field(json_schema_extra=_SUMMARY)
    roi: float | None = Field(default=None, json_schema_extra=_SUMMARY)


class TimelinePointOut(BaseModel):
    model_config = {"json_schema_extra": subjects("date")}

    date: date
    cumulative_profit: float = Field(json_schema_extra=_SUMMARY)


class BetSummaryOut(CarrierModel):
    totals: BetTotalsOut
    by_sport: list[BreakdownRowOut]
    by_market: list[BreakdownRowOut]
    by_sportsbook: list[BreakdownRowOut]
    by_bet_type: list[BreakdownRowOut]
    timeline: list[TimelinePointOut] = Field(
        description="Cumulative profit by settlement date (UTC), oldest first."
    )
    note: str
    provenance: ProvenanceOut | None = None


# ------------------------------------------------------------------ analytics
_ANALYTICS = number("derived", "tracker.analytics")


class AnalyticsRowOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key")}

    key: str
    label: str
    bets: int = Field(description="Settled bets in this group.", json_schema_extra=_ANALYTICS)
    staked: float = Field(
        description="Staked on them, void bets excluded.", json_schema_extra=_ANALYTICS
    )
    profit: float = Field(json_schema_extra=_ANALYTICS)
    roi: float | None = Field(
        default=None, description="profit / staked, as a fraction.", json_schema_extra=_ANALYTICS
    )
    win_rate: float | None = Field(
        default=None,
        description="wins / (wins + losses), as a fraction. Pushes and voids are left out.",
        json_schema_extra=_ANALYTICS,
    )


class CurrentStreakOut(BaseModel):
    model_config = {"json_schema_extra": subjects("kind")}

    kind: Literal["win", "loss", "none"] = Field(
        description="none: no settled bet with a profit or loss yet."
    )
    length: int = Field(json_schema_extra=_ANALYTICS)


class ClvBucketOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key")}

    key: str
    label: str
    count: int = Field(json_schema_extra=_ANALYTICS)


class ClvAnalyticsOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One CLV summary.")}

    sample: int = Field(
        description="Settled bets with a closing price on every leg.", json_schema_extra=_ANALYTICS
    )
    average: float | None = Field(
        default=None, description="Mean CLV, as a fraction.", json_schema_extra=_ANALYTICS
    )
    share_beating_close: float | None = Field(
        default=None,
        description="Share of the sample with a CLV above 0, as a fraction.",
        json_schema_extra=_ANALYTICS,
    )
    buckets: list[ClvBucketOut]


class StakeBucketOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key")}

    key: str
    label: str
    bets: int = Field(json_schema_extra=_ANALYTICS)
    staked: float = Field(json_schema_extra=_ANALYTICS)


class BetAnalyticsOut(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One analysis of the account.")}

    settled_count: int = Field(json_schema_extra=_ANALYTICS)
    by_odds_band: list[AnalyticsRowOut] = Field(
        description="By the bet's American price, shortest prices first. Always five rows."
    )
    by_weekday: list[AnalyticsRowOut] = Field(
        description="By the UTC weekday the bet was placed, Monday first. Always seven rows."
    )
    by_month: list[AnalyticsRowOut] = Field(
        description="By the UTC month the bet was settled (key `YYYY-MM`), oldest first."
    )
    longest_win_streak: int = Field(json_schema_extra=_ANALYTICS)
    longest_loss_streak: int = Field(json_schema_extra=_ANALYTICS)
    current_streak: CurrentStreakOut
    streak_note: str | None = Field(
        default=None,
        description=(
            "How to read the streak numbers: they describe past results only. Optional for "
            "older clients."
        ),
    )
    average_stake: float | None = Field(default=None, json_schema_extra=_ANALYTICS)
    average_odds: PriceOut | None = Field(
        default=None,
        description="Mean of the bets' decimal odds, in every format.",
        json_schema_extra=_ANALYTICS,
    )
    clv: ClvAnalyticsOut
    stake_distribution: list[StakeBucketOut]
    sample_note: str | None = Field(
        default=None,
        description="Set when fewer than 30 bets are settled: results this small are mostly noise.",
    )
    note: str
    provenance: ProvenanceOut | None = None
