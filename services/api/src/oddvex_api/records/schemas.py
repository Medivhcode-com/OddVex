"""Request and response models of the records pack (F05).

Every amount is :data:`Money`: exact text with two places, never a float. Every amount
and count of the tax-year report is a declared output of ``records.tax_year`` or
``records.loss_estimate`` (P0.2); the estimate is its own carrier, so a report without it
needs no entry for it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..provenance.schemas import CarrierModel, Money, ProvenanceOut, Ratio, number, subjects
from . import limits

TimeZone = Literal[
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Phoenix",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
    "UTC",
]
StatementKind = Literal["sportsbook_statement", "tracker_csv"]
ExportFormat = Literal["pdf", "csv_days", "csv_wagers"]
Delimiter = Literal[",", ";", "\t"]
DateFormat = Literal["iso", "us"]
DayStatus = Literal["match", "net_matches", "differs", "not_covered"]
SportsbookStatus = Literal["match", "net_matches", "total_matches", "differs", "no_statement"]

_TY = number("derived", "records.tax_year")
_EST = number("derived", "records.loss_estimate")


# --------------------------------------------------------------------- import
class StatementColumnsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str = Field(min_length=1, max_length=limits.MAX_CELL_CHARACTERS)
    profit: str | None = Field(default=None, min_length=1, max_length=limits.MAX_CELL_CHARACTERS)
    stake: str | None = Field(default=None, min_length=1, max_length=limits.MAX_CELL_CHARACTERS)
    payout: str | None = Field(default=None, min_length=1, max_length=limits.MAX_CELL_CHARACTERS)
    sportsbook: str | None = Field(
        default=None, min_length=1, max_length=limits.MAX_CELL_CHARACTERS
    )

    @model_validator(mode="after")
    def _one_amount_form(self) -> StatementColumnsIn:
        pair = (self.stake is None, self.payout is None)
        if self.profit is not None and pair != (True, True):
            raise ValueError("give profit, or stake and payout, not both")
        if self.profit is None and pair != (False, False):
            raise ValueError("give profit, or both stake and payout")
        return self


class StatementHeadersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csv: str = Field(max_length=limits.MAX_CSV_CHARACTERS)
    delimiter: Delimiter = ","


class StatementHeadersOut(BaseModel):
    headers: list[str] = Field(description="The header row, each name trimmed.")
    data_rows: int = Field(description="Data rows after the header, blank lines left out.")


class StatementImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=limits.LABEL_CHARACTERS)
    kind: StatementKind
    sportsbook: str | None = Field(
        default=None,
        min_length=1,
        max_length=limits.SPORTSBOOK_CHARACTERS,
        description="The one sportsbook of the file. Omit when `columns.sportsbook` is given.",
    )
    period_start: date = Field(description="The first day the file covers, inclusive.")
    period_end: date = Field(description="The last day the file covers, inclusive.")
    delimiter: Delimiter = ","
    date_format: DateFormat = Field(description="`iso` is YYYY-MM-DD; `us` is M/D/YYYY.")
    columns: StatementColumnsIn
    csv: str = Field(
        max_length=limits.MAX_CSV_CHARACTERS,
        description=(
            "The file's text, header row first. At most 60,000 characters, and the whole "
            "request at most 64 KiB: split a longer file by period, one file per month."
        ),
    )

    @model_validator(mode="after")
    def _consistent(self) -> StatementImportIn:
        if (self.sportsbook is None) == (self.columns.sportsbook is None):
            raise ValueError("give sportsbook or columns.sportsbook, exactly one")
        if self.period_end < self.period_start:
            raise ValueError("period_end must not be before period_start")
        return self


class StatementOut(BaseModel):
    id: str
    label: str
    kind: StatementKind
    sportsbook: str | None = Field(description="The one sportsbook of the file, if it had one.")
    sportsbooks: list[str] = Field(description="Every sportsbook the file covers.")
    unmatched_sportsbooks: list[str] = Field(
        description=(
            "Sportsbooks of the file that match no sportsbook in your tracker (compared "
            "without case): check the spelling, or every bet there shows as missing."
        )
    )
    period_start: date
    period_end: date
    rows: int = Field(description="Wager lines stored.")
    created_at: datetime


# --------------------------------------------------------------------- overview
class RecordsLimitsOut(BaseModel):
    statements: int
    rows: int
    rows_per_statement: int
    csv_characters: int
    body_bytes: int = Field(description="The largest request body the API accepts.")
    sportsbooks_per_statement: int
    sportsbooks_per_account: int


class RecordsUsageOut(BaseModel):
    statements: int
    rows: int


class RecordsOverviewOut(BaseModel):
    time_zone: TimeZone
    current_tax_year: int = Field(description="The current year in `time_zone`.")
    tax_years: list[int] = Field(
        description=(
            "Years that can be viewed, newest first: from the year of your earliest "
            "settled bet or statement (2000 at the earliest) to the current year."
        )
    )
    time_zones: list[TimeZone]
    tracker_sportsbooks: list[str] = Field(
        description="The sportsbook names in your tracker, for the import form's choices."
    )
    statements: list[StatementOut]
    limits: RecordsLimitsOut
    used: RecordsUsageOut


# ---------------------------------------------------------------------- report
class RecordsTotalsOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="The tax year's totals.")}

    wagers: int = Field(
        description="Settled bets counted in the tax year, with an amount.",
        json_schema_extra=_TY,
    )
    winnings: Money = Field(description="Sum of the profits above zero.", json_schema_extra=_TY)
    losses: Money = Field(
        description="Sum of the losses (profits below zero), as a positive amount.",
        json_schema_extra=_TY,
    )
    net: Money = Field(description="winnings - losses.", json_schema_extra=_TY)
    dated_by_placement: int = Field(
        description="Counted bets with no settlement time, dated by placement instead.",
        json_schema_extra=_TY,
    )
    wagers_without_amount: int = Field(
        description="Settled bets of the year with no profit recorded: left out of every figure.",
        json_schema_extra=_TY,
    )


class SportsbookRecordOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook")}

    sportsbook: str
    wagers: int = Field(json_schema_extra=_TY)
    winnings: Money = Field(json_schema_extra=_TY)
    losses: Money = Field(json_schema_extra=_TY)
    net: Money = Field(json_schema_extra=_TY)
    covered_days: int = Field(
        description="Days of the year a statement for this sportsbook covers.",
        json_schema_extra=_TY,
    )
    tracker_covered_winnings: Money = Field(
        description="The tracker's winnings on covered days.", json_schema_extra=_TY
    )
    tracker_covered_losses: Money = Field(json_schema_extra=_TY)
    tracker_covered_net: Money = Field(json_schema_extra=_TY)
    statement_wagers: int = Field(
        description="Statement lines on covered days.", json_schema_extra=_TY
    )
    statement_winnings: Money = Field(json_schema_extra=_TY)
    statement_losses: Money = Field(json_schema_extra=_TY)
    statement_net: Money = Field(json_schema_extra=_TY)
    difference_winnings: Money = Field(
        description="statement_winnings - tracker_covered_winnings.", json_schema_extra=_TY
    )
    difference_losses: Money = Field(json_schema_extra=_TY)
    difference_net: Money = Field(json_schema_extra=_TY)
    status: SportsbookStatus = Field(
        description=(
            "no_statement: no covered day. match: every covered day matches. net_matches: "
            "no covered day differs and some match only in net. total_matches: some days "
            "differ but the covered totals match (a book that dates bets in another time "
            "zone). differs: otherwise."
        )
    )


class RecordDayOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook", "date")}

    sportsbook: str
    date: date
    wagers: int = Field(json_schema_extra=_TY)
    winnings: Money = Field(json_schema_extra=_TY)
    losses: Money = Field(json_schema_extra=_TY)
    net: Money = Field(json_schema_extra=_TY)
    covered: bool = Field(description="A statement for this sportsbook covers the day.")
    statement_wagers: int | None = Field(json_schema_extra=_TY)
    statement_winnings: Money | None = Field(json_schema_extra=_TY)
    statement_losses: Money | None = Field(json_schema_extra=_TY)
    statement_net: Money | None = Field(json_schema_extra=_TY)
    status: DayStatus


class MissingPeriodOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook", "start", "end")}

    sportsbook: str
    start: date
    end: date
    days: int = Field(json_schema_extra=_TY)
    wagers: int = Field(
        description="Tracker bets in the period: they have no statement to compare with.",
        json_schema_extra=_TY,
    )


class ReportStatementOut(BaseModel):
    statement_id: str
    label: str
    kind: StatementKind
    period_start: date
    period_end: date


class TaxEstimateOut(CarrierModel):
    """Only while the `tax_estimate` flag is on. An estimate, not tax advice."""

    model_config = {"json_schema_extra": subjects("status")}

    status: Literal["estimated", "no_rule_for_year"]
    label: str
    explanation: str
    as_of: datetime = Field(description="When this estimate was computed.")
    wagers: int = Field(description="Bets the estimate counts.", json_schema_extra=_EST)
    wagers_without_amount: int = Field(
        description="Settled bets left out because no profit is recorded.",
        json_schema_extra=_EST,
    )
    winnings: Money = Field(json_schema_extra=_EST)
    losses: Money = Field(json_schema_extra=_EST)
    loss_fraction: Ratio | None = Field(json_schema_extra=_EST)
    loss_cap: Money | None = Field(
        description="loss_fraction x losses, rounded half up to the cent.",
        json_schema_extra=_EST,
    )
    deductible_estimate: Money | None = Field(
        description="The lesser of loss_cap and winnings.", json_schema_extra=_EST
    )
    limited_by: Literal["winnings", "losses"] | None
    checked_on: date | None = Field(description="When the rule was last checked.")
    citation: str | None
    provenance: ProvenanceOut | None = None


class TaxYearReportOut(CarrierModel):
    model_config = {"json_schema_extra": subjects("time_zone")}

    tax_year: int = Field(json_schema_extra=_TY)
    time_zone: TimeZone
    as_of: datetime = Field(description="The clock the report was computed with.")
    through: date = Field(
        description="Missing periods run to this day: 31 December, or today in time_zone."
    )
    totals: RecordsTotalsOut
    by_sportsbook: list[SportsbookRecordOut]
    days: list[RecordDayOut] = Field(
        description="One entry per sportsbook and day with a bet or a statement line."
    )
    missing_periods: list[MissingPeriodOut]
    statements: list[ReportStatementOut]
    estimate: TaxEstimateOut | None = Field(
        default=None, description="Present only while the `tax_estimate` flag is on."
    )
    note: str
    provenance: ProvenanceOut | None = None


class RecordsExportOut(BaseModel):
    filename: str
    media_type: Literal["application/pdf", "text/csv"]
    content_base64: str = Field(description="The file, base64-encoded.")


# --------------------------------------------------------------- account export
class ExportedStatementRowOut(BaseModel):
    sportsbook: str
    settled_on: date
    profit: str | None
    stake: str | None
    payout: str | None


class ExportedStatementOut(BaseModel):
    id: str
    kind: str
    label: str
    sportsbook: str | None
    sportsbooks: list[str]
    period_start: date
    period_end: date
    created_at: datetime
    rows: list[ExportedStatementRowOut]
