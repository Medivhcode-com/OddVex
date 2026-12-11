"""Response models of the Leak Report (F03).

Every number, ``PriceOut`` and label of a figure is an output of one ``leak.week`` call
(P0.2), declared below and bound by the builder; the week fields are the request's own
clock and query. A suppressed answer holds no figure: every section is null.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from ..schemas import DataMode, PriceOut, SportsbookRef

_M = "leak.week"
_DERIVED = number("derived", _M)
_SETTING = number("setting", _M)

IntervalReason = Literal["too_few_bets", "no_variation"]
SectionStatus = Literal["ok", "too_many_bets"]
CostReason = Literal[
    "not_a_single",
    "void",
    "leg_not_structured",
    "not_captured",
    "archive_gap",
    "archive_pruned",
    "stale_at_placement",
    "no_usable_quote",
    "none_at_your_books",
    "books_unknown",
    "placed_in_future",
    "awaiting_capture",
]
ClvReason = Literal[
    "not_a_single",
    "void",
    "leg_not_structured",
    "not_captured",
    "archive_gap",
    "archive_pruned",
    "not_closed",
    "close_not_captured",
    "placed_after_close",
    "stale_at_close",
    "no_usable_quote",
    "none_at_your_books",
    "books_unknown",
    "price_out_of_range",
    "placed_in_future",
    "start_not_seen",
    "start_time_passed_upcoming",
]

_INTERVAL = (
    "`too_few_bets`: fewer than `min_interval_sample` bets, so no interval. "
    "`no_variation`: every bet had the same rate, so no interval. Null when the bounds "
    "are given, or when there is no rate."
)


class LeakReasonOut(BaseModel):
    model_config = {"json_schema_extra": subjects("reason")}

    reason: str = Field(description="Why bets could not be priced.")
    count: int = Field(description="Bets with this reason.", json_schema_extra=_DERIVED)


class LeakCostOut(BaseModel):
    model_config = {"json_schema_extra": subjects("status", "interval_reason")}

    status: SectionStatus = Field(
        description="`too_many_bets`: the week has more than `max_bets` bets; no figure."
    )
    priced: int | None = Field(
        default=None,
        description="Single bets OddVex could price at placement.",
        json_schema_extra=_DERIVED,
    )
    not_priced: int | None = Field(
        default=None,
        description="Bets it could not price (see `reasons`).",
        json_schema_extra=_DERIVED,
    )
    at_or_better: int | None = Field(
        default=None,
        description=(
            "Priced bets placed at or above the best price at your books, the best price "
            "taken to the 6 decimal places a bet's price is recorded at (so a bet entered at "
            "exactly the best price counts)."
        ),
        json_schema_extra=_DERIVED,
    )
    overpaid: float | None = Field(
        default=None,
        description=(
            "Dollars paid above the best price at your books when placed: per bet, stake x "
            "(1 - your price / best price), never below 0, to the cent; summed. The best "
            "price is taken to the 6 decimal places a bet's price is recorded at. 0 when no "
            "bet was priced (`priced` is 0)."
        ),
        json_schema_extra=_DERIVED,
    )
    staked: float | None = Field(
        default=None, description="The stakes of the priced bets.", json_schema_extra=_DERIVED
    )
    share: float | None = Field(
        default=None,
        description="`overpaid` / `staked`, a fraction.",
        json_schema_extra=_DERIVED,
    )
    share_low: float | None = Field(
        default=None, description="95% interval, lower bound.", json_schema_extra=_DERIVED
    )
    share_high: float | None = Field(
        default=None, description="95% interval, upper bound.", json_schema_extra=_DERIVED
    )
    interval_reason: IntervalReason | None = Field(default=None, description=_INTERVAL)
    reasons: list[LeakReasonOut] | None = None


class LeakResultsOut(BaseModel):
    model_config = {"json_schema_extra": subjects("interval_reason")}

    settled: int = Field(json_schema_extra=_DERIVED)
    pending: int = Field(json_schema_extra=_DERIVED)
    without_amount: int = Field(
        description="Settled bets with no recorded profit (an import without an amount).",
        json_schema_extra=_DERIVED,
    )
    sample: int = Field(
        description="Settled bets, not void, with a recorded profit.", json_schema_extra=_DERIVED
    )
    staked: float = Field(json_schema_extra=_DERIVED)
    profit: float = Field(json_schema_extra=_DERIVED)
    roi: float | None = Field(
        default=None, description="`profit` / `staked`, a fraction.", json_schema_extra=_DERIVED
    )
    roi_low: float | None = Field(default=None, json_schema_extra=_DERIVED)
    roi_high: float | None = Field(default=None, json_schema_extra=_DERIVED)
    interval_reason: IntervalReason | None = Field(default=None, description=_INTERVAL)


class LeakClvOut(BaseModel):
    model_config = {"json_schema_extra": subjects("status", "interval_reason")}

    status: SectionStatus
    sample: int | None = Field(
        default=None, description="Single bets with a CLV.", json_schema_extra=_DERIVED
    )
    beat_close: int | None = Field(
        default=None,
        description="Bets whose price was better than the best close at your books.",
        json_schema_extra=_DERIVED,
    )
    average: float | None = Field(
        default=None,
        description=(
            "Mean of your price / best price at your books at the last pregame capture - 1, "
            "the best price taken to the 6 decimal places a bet's price is recorded at. "
            "It can differ from the tracker's CLV, which uses the closing price recorded "
            "on the bet."
        ),
        json_schema_extra=_DERIVED,
    )
    low: float | None = Field(default=None, json_schema_extra=_DERIVED)
    high: float | None = Field(default=None, json_schema_extra=_DERIVED)
    interval_reason: IntervalReason | None = Field(default=None, description=_INTERVAL)
    pending_close: int | None = Field(
        default=None,
        description="Bets whose game has not closed in the archive yet.",
        json_schema_extra=_DERIVED,
    )
    not_priced: int | None = Field(default=None, json_schema_extra=_DERIVED)
    reasons: list[LeakReasonOut] | None = None


class LeakQuoteOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook.key")}

    price: PriceOut = Field(json_schema_extra=_DERIVED)
    sportsbook: SportsbookRef
    captured_at: datetime = Field(description="When the archive captured this quote.")


class LeakTypeOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key", "interval_reason")}

    key: str = Field(description="The bet type: straight, parlay, sgp or future.")
    bets: int = Field(json_schema_extra=_DERIVED)
    settled: int = Field(json_schema_extra=_DERIVED)
    sample: int = Field(json_schema_extra=_DERIVED)
    staked: float = Field(json_schema_extra=_DERIVED)
    profit: float = Field(json_schema_extra=_DERIVED)
    roi: float | None = Field(default=None, json_schema_extra=_DERIVED)
    roi_low: float | None = Field(default=None, json_schema_extra=_DERIVED)
    roi_high: float | None = Field(default=None, json_schema_extra=_DERIVED)
    interval_reason: IntervalReason | None = Field(default=None, description=_INTERVAL)


class LeakBetOut(BaseModel):
    model_config = {"json_schema_extra": subjects("bet_id", "cost_reason", "clv_reason")}

    bet_id: str
    placed_at: datetime
    bet_type: str
    selection: str | None = Field(
        default=None, description="The first leg's text, as you recorded it."
    )
    event_label: str | None = Field(default=None, description="The first leg's event text.")
    market: str | None = None
    status: str
    result: str | None = None
    stake: float = Field(json_schema_extra=_DERIVED)
    your_price: PriceOut = Field(
        description="The price recorded on the bet.", json_schema_extra=_DERIVED
    )
    best: LeakQuoteOut | None = Field(
        default=None, description="The best price at your books when the bet was placed."
    )
    best_overall: LeakQuoteOut | None = Field(
        default=None, description="The best price at any book then."
    )
    overpaid: float | None = Field(default=None, json_schema_extra=_DERIVED)
    cost_reason: CostReason | None = None
    close: LeakQuoteOut | None = Field(
        default=None, description="The best price at your books at the last pregame capture."
    )
    clv: float | None = Field(default=None, json_schema_extra=_DERIVED)
    clv_reason: ClvReason | None = None


_WEEK_DOC = {
    "week": "The ISO week, such as `2026-W11`: Monday 00:00 UTC to the next Monday.",
    "complete": "Whether the week has ended.",
    "previous_week": "The week before, when your plan allows it; else null.",
    "next_week": "The week after; null for the current week.",
    "suppressed": "True while Quiet Mode is on: every figure is then null.",
}


class _LeakWeek(CarrierModel):
    week: str = Field(description=_WEEK_DOC["week"])
    starts_at: datetime
    ends_at: datetime
    complete: bool = Field(description=_WEEK_DOC["complete"])
    as_of: datetime = Field(description="The clock of this answer.")
    previous_week: str | None = Field(default=None, description=_WEEK_DOC["previous_week"])
    next_week: str | None = Field(default=None, description=_WEEK_DOC["next_week"])
    suppressed: bool = Field(description=_WEEK_DOC["suppressed"])
    note: str | None = None
    data_mode: DataMode
    books: list[str] | None = Field(
        default=None, description="The sportsbook keys counted as your books."
    )
    books_source: Literal["profile", "bets", "none"] | None = None
    bets_count: int | None = Field(
        default=None, description="Your bets placed in the week.", json_schema_extra=_DERIVED
    )
    max_bets: int | None = Field(
        default=None,
        description="Most bets in a week that get cost and CLV figures.",
        json_schema_extra=_SETTING,
    )
    min_interval_sample: int | None = Field(
        default=None,
        description="Fewest bets an interval is given for.",
        json_schema_extra=_SETTING,
    )
    max_gap_seconds: int | None = Field(
        default=None,
        description="Longest gap between a capture and a price the archive accepts.",
        json_schema_extra=_SETTING,
    )


class LeakWeekOut(_LeakWeek):
    model_config = {"json_schema_extra": subjects(reason="One week per answer.")}

    placement_pruning_possible: bool | None = Field(
        default=None,
        description=(
            "True once the retention prune may have reduced captures that this week's bets "
            "are priced from: from `snapshot_retention_days` (7) after the week started, "
            "less `max_gap_seconds`. Older placement captures of popular games are not all "
            "kept, so some cost figures may no longer be given (their reason says "
            "`archive_pruned`)."
        ),
    )
    cost: LeakCostOut | None = None
    results: LeakResultsOut | None = None
    clv: LeakClvOut | None = None
    provenance: ProvenanceOut | None = None


class LeakBreakdownOut(_LeakWeek):
    model_config = {"json_schema_extra": subjects("bets_status")}

    bets_status: SectionStatus | None = Field(
        default=None, description="`too_many_bets`: `bets` is empty for this week."
    )
    by_bet_type: list[LeakTypeOut] | None = None
    bets: list[LeakBetOut] | None = None
    provenance: ProvenanceOut | None = None


__all__ = [
    "ClvReason",
    "CostReason",
    "LeakBetOut",
    "LeakBreakdownOut",
    "LeakClvOut",
    "LeakCostOut",
    "LeakQuoteOut",
    "LeakReasonOut",
    "LeakResultsOut",
    "LeakTypeOut",
    "LeakWeekOut",
]
