"""Request and response models of bet tags (F15)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from .limits import EXPORT_PAGE, MAX_TAGS_PER_BET
from .rules import Conditions

_TALLY = "A count of the account's own rows: a tally, no calculation."
_RESULTS = number("derived", "tracker.tag_results")


# ------------------------------------------------------------------------ tags
class BetTagIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        min_length=1,
        max_length=200,
        description=(
            "1 to 40 characters once surrounding blanks are removed, without control "
            "characters. Unique per account whatever the case and spacing (accents count)."
        ),
    )


class BetTagOut(BaseModel):
    id: str
    name: str
    bet_count: int = Field(
        description="Your bets that carry this tag.",
        json_schema_extra=number("tally", reason=_TALLY),
    )
    created_at: datetime


class BetTagLimitsOut(BaseModel):
    tags_per_account: int = Field(json_schema_extra=number("tally", reason="A fixed cap."))
    tags_per_bet: int = Field(json_schema_extra=number("tally", reason="A fixed cap."))
    rules_per_account: int = Field(json_schema_extra=number("tally", reason="A fixed cap."))
    name_length: int = Field(json_schema_extra=number("tally", reason="A fixed cap."))
    import_body_bytes: int = Field(
        description=(
            "Largest JSON body of one `POST /v1/bets/import-csv` part, in bytes (UTF-8). "
            "Split a larger file into parts at record boundaries."
        ),
        json_schema_extra=number("tally", reason="A fixed cap."),
    )


class BetTagListOut(BaseModel):
    tags: list[BetTagOut] = Field(description="In tag name order.")
    limits: BetTagLimitsOut


class BetTagsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag_ids: list[str] = Field(
        max_length=50,
        description=f"The bet's tags after this call (at most {MAX_TAGS_PER_BET}); [] removes all.",
    )


class BetTagsOfBetOut(BaseModel):
    bet_id: str
    tag_ids: list[str] = Field(description="In tag name order.")


# ----------------------------------------------------------------------- rules
class BetTagRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag_id: str = Field(max_length=32)
    conditions: Conditions
    apply_to_existing: bool = Field(
        default=True, description="Also tag the bets already in your account that match."
    )


class BetTagRuleOut(BaseModel):
    id: str
    tag_id: str
    conditions: Conditions
    created_at: datetime


class RuleApplyCountsOut(BaseModel):
    examined: int = Field(json_schema_extra=number("tally", reason=_TALLY))
    matched: int = Field(json_schema_extra=number("tally", reason=_TALLY))
    linked: int = Field(json_schema_extra=number("tally", reason=_TALLY))
    already_linked: int = Field(json_schema_extra=number("tally", reason=_TALLY))
    skipped_full: int = Field(
        description=f"Matching bets that already carry {MAX_TAGS_PER_BET} tags.",
        json_schema_extra=number("tally", reason=_TALLY),
    )


class BetTagRuleCreatedOut(BaseModel):
    rule: BetTagRuleOut
    applied: RuleApplyCountsOut | None = Field(
        default=None, description="Null when `apply_to_existing` was false."
    )


class BetTagRuleApplyOut(RuleApplyCountsOut):
    rule_id: str


# --------------------------------------------------------------------- results
class TagResultRowOut(BaseModel):
    model_config = {
        "json_schema_extra": subjects("tag_id", "status", "interval_status", "clv_status")
    }

    tag_id: str
    name: str = Field(description="The tag's name, shown beside its results.")
    settled: int = Field(description="Settled bets with this tag.", json_schema_extra=_RESULTS)
    counted: int = Field(
        description="Settled bets that are not void and have a recorded amount: ROI is over these.",
        json_schema_extra=_RESULTS,
    )
    unpriced: int = Field(
        description="Settled bets with no recorded amount (left out of ROI).",
        json_schema_extra=_RESULTS,
    )
    status: Literal["ok", "not_enough_data"]
    staked: float | None = Field(default=None, json_schema_extra=_RESULTS)
    profit: float | None = Field(default=None, json_schema_extra=_RESULTS)
    roi: float | None = Field(
        default=None, description="profit / staked, as a fraction.", json_schema_extra=_RESULTS
    )
    interval_status: Literal["ok", "no_spread"] | None = Field(
        default=None,
        description=(
            "no_spread: every counted bet returned the same share of its stake, so there is "
            "no range. Null while status is not_enough_data."
        ),
    )
    roi_low: float | None = Field(
        default=None,
        description="Low end of the 95% interval for ROI, as a fraction, at least -1.",
        json_schema_extra=_RESULTS,
    )
    roi_high: float | None = Field(
        default=None,
        description="High end of the 95% interval for ROI, as a fraction.",
        json_schema_extra=_RESULTS,
    )
    clv_sample: int = Field(
        description="Settled bets with this tag that have a closing price on every leg.",
        json_schema_extra=_RESULTS,
    )
    clv_status: Literal["ok", "not_enough_data"]
    avg_clv: float | None = Field(
        default=None, description="Mean CLV, as a fraction.", json_schema_extra=_RESULTS
    )


class TagResultsOut(CarrierModel):
    model_config = {
        "json_schema_extra": subjects(reason="One set of results for the account's tags.")
    }

    as_of: datetime
    min_settled_bets: int = Field(
        description="Counted bets a tag needs before its figures are shown.",
        json_schema_extra=_RESULTS,
    )
    tags: list[TagResultRowOut] = Field(description="In tag name order.")
    note: str
    provenance: ProvenanceOut | None = None


# ------------------------------------------------------------------------- CSV
class BetCsvPageOut(BaseModel):
    format: Literal["oddvex-bets-csv-1"]
    filename: str
    rows: int = Field(
        description=f"Bets on this page (at most {EXPORT_PAGE}).",
        json_schema_extra=number("tally", reason="A tally of rows; no calculation."),
    )
    next_cursor: str | None = Field(
        default=None, description="Send it as `cursor` for the next page; null on the last."
    )
    csv: str = Field(
        description=(
            "RFC 4180 text, CRLF line ends. The page without a cursor starts with a byte "
            "order mark and the header row; later pages hold data rows only, so the pages "
            "join into one file."
        )
    )


class BetCsvImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csv: str = Field(description="One part of an `oddvex-bets-csv-1` file, header row first.")
    first_row: int = Field(
        default=2,
        ge=2,
        le=10_000_000,
        description="The row of the whole file (header = row 1) that this part's first bet is on.",
    )


class BetCsvImportOut(BaseModel):
    rows: int = Field(json_schema_extra=number("tally", reason="A tally of rows; no calculation."))
    imported: int = Field(
        json_schema_extra=number("tally", reason="A tally of rows; no calculation.")
    )
    duplicates: int = Field(
        description="Rows whose bet is already in your account; not changed.",
        json_schema_extra=number("tally", reason="A tally of rows; no calculation."),
    )
    tags_created: int = Field(
        json_schema_extra=number("tally", reason="A tally of rows; no calculation.")
    )
    tags_linked: int = Field(
        json_schema_extra=number("tally", reason="A tally of rows; no calculation.")
    )
    tags_linked_to_duplicates: int = Field(
        description="Tags from the file added to bets already in your account.",
        json_schema_extra=number("tally", reason="A tally of rows; no calculation."),
    )
    tags_skipped_full: int = Field(
        description=(
            "Tags from the file not added to a bet already in your account, because that bet "
            "already carries 5 tags. The tags are still created."
        ),
        json_schema_extra=number("tally", reason="A tally of rows; no calculation."),
    )
    message: str


# -------------------------------------------------------------- account export
class ExportBetTagRuleOut(BaseModel):
    id: str
    conditions: dict[str, str]
    created_at: datetime


class ExportBetTagOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    rules: list[ExportBetTagRuleOut]


class ExportBetTagLinkOut(BaseModel):
    bet_id: str
    tag_id: str
    via: Literal["hand", "rule", "import"]
    created_at: datetime
