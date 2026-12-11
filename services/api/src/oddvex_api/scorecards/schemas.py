"""Response models of the open scorecard routes (F12).

Every figure carries its sample size in records and in games and a 95% interval, or is
withheld (null). Every count printed beside a figure is an output of the same
``scorecard.series_summary`` call as the figure. The game-level coverage counts come from
one aggregate over the stored game rows and are tallies. A record's numbers are the stored
outputs of ``scorecard.value_flag``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from ..schemas import DataMode, PriceOut, SportsbookRef, TeamRef

SignalKey = Literal["value_flags"]

_SUMMARY = "scorecard.series_summary"
_FLAG = "scorecard.value_flag"
_DERIVED = number("derived", _SUMMARY)
_SETTING = number("setting", _SUMMARY)
_STORED = number("derived", _FLAG, stored=True)


def _tally(what: str) -> dict[str, Any]:
    return number("tally", reason=f"A count of stored {what}; no rule.")


def _identifier(what: str) -> dict[str, Any]:
    return number("identifier", reason=f"{what}: a label, not a quantity.")


# ------------------------------------------------------------------ the index
class ScorecardSeriesBriefOut(BaseModel):
    """One series: its method versions and how much it holds. The counts are stored rows
    up to the response's bound (the newest game included); on the series route they are
    the same values as the summary's ``records`` and ``games``."""

    id: int = Field(json_schema_extra=_identifier("The series id"))
    signal_method: str
    signal_version: int = Field(json_schema_extra=_identifier("The signal method's version"))
    scoring_method: str
    scoring_version: int = Field(json_schema_extra=_identifier("The scoring method's version"))
    rules_version: int = Field(json_schema_extra=_identifier("The builder rules' version"))
    started_at: datetime = Field(
        description="When the series began; only games first captured after it are in it."
    )
    current: bool = Field(description="Whether new games are still added to this series.")
    as_of: datetime | None = Field(
        description="When the newest game in this answer was scored; null for an empty series."
    )
    records: int = Field(json_schema_extra=_tally("records"))
    games_with_records: int = Field(json_schema_extra=_tally("games with at least one record"))
    games_considered: int = Field(json_schema_extra=_tally("games, scored or not"))
    full: bool = Field(description="A full series takes no further game.")


class ScorecardSignalOut(BaseModel):
    key: SignalKey
    name: str
    description: str
    series: list[ScorecardSeriesBriefOut] = Field(description="Oldest first.")


class ScorecardIndexOut(BaseModel):
    data_mode: DataMode
    as_of: datetime | None = Field(
        description="The newest `as_of` of the series listed; null when none has a game."
    )
    signals: list[ScorecardSignalOut]


# ------------------------------------------------------------------ the summary
class ScorecardFigureOut(BaseModel):
    """A mean or a rate with its sample and 95% game-clustered interval. ``value`` and the
    interval are null below the minimum sample (records or games)."""

    model_config = {"json_schema_extra": subjects(reason="One figure of its summary.")}

    sample_size: int = Field(description="Records it is computed over.", json_schema_extra=_DERIVED)
    games: int = Field(description="Distinct games among them.", json_schema_extra=_DERIVED)
    value: float | None = Field(json_schema_extra=_DERIVED)
    ci_low: float | None = Field(json_schema_extra=_DERIVED)
    ci_high: float | None = Field(json_schema_extra=_DERIVED)


class ScorecardResultsOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One count per result.")}

    won: int = Field(json_schema_extra=_DERIVED)
    lost: int = Field(json_schema_extra=_DERIVED)
    push: int = Field(json_schema_extra=_DERIVED)
    no_result: int = Field(
        description="Records without a final score by the deadline.", json_schema_extra=_DERIVED
    )


class ScorecardWithoutCloseOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One count per reason.")}

    no_closing_capture: int = Field(json_schema_extra=_DERIVED)
    line_not_quoted_at_close: int = Field(json_schema_extra=_DERIVED)
    too_few_books_at_close: int = Field(json_schema_extra=_DERIVED)


class ScorecardBinOut(BaseModel):
    """One calibration bin of the consensus probability at the flag, over the records with
    a result of won or lost."""

    model_config = {
        "json_schema_extra": subjects(reason="One bin; its edges are fixed by the method.")
    }

    low: float = Field(json_schema_extra=_SETTING)
    high: float = Field(json_schema_extra=_SETTING)
    sample_size: int = Field(json_schema_extra=_DERIVED)
    games: int = Field(json_schema_extra=_DERIVED)
    mean_predicted: float | None = Field(json_schema_extra=_DERIVED)
    won: int = Field(json_schema_extra=_DERIVED)
    observed_rate: float | None = Field(json_schema_extra=_DERIVED)
    ci_low: float | None = Field(json_schema_extra=_DERIVED)
    ci_high: float | None = Field(json_schema_extra=_DERIVED)


class ScorecardSummaryOut(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One summary of a series.")}

    records: int = Field(json_schema_extra=_DERIVED)
    games: int = Field(description="Distinct games with a record.", json_schema_extra=_DERIVED)
    min_sample: int = Field(
        description="Records a figure needs before it is shown.", json_schema_extra=_SETTING
    )
    min_games: int = Field(
        description="Games a figure needs before it is shown.", json_schema_extra=_SETTING
    )
    confidence_level: float = Field(json_schema_extra=_SETTING)
    mean_clv: ScorecardFigureOut = Field(
        description=(
            "Mean closing line value: flagged decimal price times the closing probability, less 1."
        )
    )
    beat_close_rate: ScorecardFigureOut = Field(
        description="Share of the records compared with the close whose CLV is above zero."
    )
    beat_close_count: int = Field(json_schema_extra=_DERIVED)
    results: ScorecardResultsOut
    records_without_close: ScorecardWithoutCloseOut
    calibration: list[ScorecardBinOut] = Field(description="Five bins, lowest first.")
    mean_edge_at_flag: ScorecardFigureOut = Field(
        description=(
            "The method's own estimate when it flagged the price. Flags are chosen because "
            "it is above zero, so it is not a measured return."
        )
    )
    provenance: ProvenanceOut | None = None


class ScorecardAbstentionsOut(BaseModel):
    """Coverage: what the series considered and did not score or compare."""

    games_scored: int = Field(json_schema_extra=_tally("games scored"))
    games_archive_pruned: int = Field(json_schema_extra=_tally("games the prune had reduced"))
    games_error: int = Field(json_schema_extra=_tally("games whose archive read was refused"))
    games_no_live_capture: int = Field(json_schema_extra=_tally("games never seen in progress"))
    games_listed_upcoming: int = Field(
        json_schema_extra=_tally("games still listed upcoming at the deadline")
    )
    games_without_closing: int = Field(json_schema_extra=_tally("scored games without a close"))
    games_without_final: int = Field(json_schema_extra=_tally("scored games without a final score"))
    games_with_capture_gaps: int = Field(
        json_schema_extra=_tally("scored games with a gap between captures")
    )
    captures_read: int = Field(json_schema_extra=_tally("pregame captures read"))
    captures_skipped: int = Field(json_schema_extra=_tally("older pregame captures not read"))
    outcome_checks: int = Field(json_schema_extra=_tally("outcome comparisons"))
    outcome_abstentions: int = Field(
        json_schema_extra=_tally("comparisons with fewer than 2 other books")
    )
    flags_over_cap: int = Field(json_schema_extra=_tally("flags beyond the per-game cap"))
    flag_errors: int = Field(json_schema_extra=_tally("flags whose calculation refused"))


class ScorecardSeriesOut(BaseModel):
    signal: SignalKey
    series: ScorecardSeriesBriefOut
    data_mode: DataMode
    as_of: datetime | None = Field(
        description="When the newest game in this answer was scored; null for an empty series."
    )
    method: str = Field(description="How the signal flags a price.")
    scoring: str = Field(description="How a flag is recorded and scored.")
    limits: list[str] = Field(description="What these records do not tell you.")
    summary: ScorecardSummaryOut | None = Field(
        description="Null for a viewer in Quiet Mode (header `X-OddVex-Suppressed`)."
    )
    abstentions: ScorecardAbstentionsOut


# ------------------------------------------------------------------ records
class ScorecardEventOut(BaseModel):
    id: str
    league: str
    start_time: datetime
    home_team: TeamRef
    away_team: TeamRef


class ScorecardRecordOut(CarrierModel):
    """One value flag, its comparison with the closing line and its result: the stored
    outputs of ``scorecard.value_flag``, written once after the game and never changed."""

    model_config = {"json_schema_extra": subjects(reason="One stored value flag record.")}

    id: int = Field(json_schema_extra=_identifier("The record id"))
    flagged_at: datetime = Field(description="The snapshot archive capture that flagged it.")
    scored_at: datetime = Field(description="When the game was scored and the record written.")
    event: ScorecardEventOut
    market: str
    outcome_key: str
    outcome_name: str
    line: float | None = Field(
        description="The outcome's own line (spread and total).", json_schema_extra=_STORED
    )
    sportsbook: SportsbookRef
    price: PriceOut = Field(description="The flagged price.", json_schema_extra=_STORED)
    consensus_probability: float = Field(
        description="Mean no-vig probability of the other books on the same line at the flag.",
        json_schema_extra=_STORED,
    )
    books_in_consensus: int = Field(json_schema_extra=_STORED)
    edge: float = Field(
        description="The method's own estimate at the flag (positive by selection).",
        json_schema_extra=_STORED,
    )
    closing_captured_at: datetime | None = Field(
        description="The closing capture; null without a valid close."
    )
    closing_probability: float | None = Field(
        description="Mean no-vig probability of every book on the same line at the close.",
        json_schema_extra=_STORED,
    )
    closing_books: int | None = Field(json_schema_extra=_STORED)
    clv: float | None = Field(
        description="Flagged decimal price times the closing probability, less 1.",
        json_schema_extra=_STORED,
    )
    beat_close: bool | None = Field(description="Whether the CLV is above zero.")
    closing_reason: (
        Literal["no_closing_capture", "line_not_quoted_at_close", "too_few_books_at_close"] | None
    ) = Field(description="Why there is no comparison with the close.")
    result: Literal["won", "lost", "push"] | None = Field(
        description="Graded on the outcome's own line; null without a final score."
    )
    provenance: ProvenanceOut | None = None


class ScorecardRecordPageOut(BaseModel):
    data_mode: DataMode
    series_id: int = Field(json_schema_extra=_identifier("The series id"))
    as_of: datetime | None = Field(
        description="When the newest game in this answer was scored; null for an empty series."
    )
    next_before: int | None = Field(
        description="Pass as `before` for the next page; null when there is none.",
        json_schema_extra=_identifier("A record id"),
    )
    records: list[ScorecardRecordOut] = Field(
        description="Newest first. Empty for a viewer in Quiet Mode (header `X-OddVex-Suppressed`)."
    )
