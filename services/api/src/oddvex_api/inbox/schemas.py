"""Sync inbox API models (F02). The server writes every sentence; clients only show them."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..provenance.schemas import number
from ..sync.schemas import SyncRunOut

InboxKind = Literal["gap", "duplicate", "grading"]
InboxAction = Literal["correct", "dismiss"]
CoverageState = Literal["checked", "partial", "none"]
#: The shape of an exception id: its kind and 32 hex characters.
EXCEPTION_ID_PATTERN = r"^(gap|duplicate|grading)_[0-9a-f]{32}$"
RESOLUTION_ID_PATTERN = r"^[0-9a-f]{32}$"


class DateRangeOut(BaseModel):
    from_date: date = Field(description="First date, inclusive (UTC).")
    to_date: date = Field(description="Last date, inclusive (UTC).")


class InboxBetOut(BaseModel):
    """One bet as one side recorded it: stored values only, nothing calculated."""

    bet_id: str | None = Field(description="The OddVex bet. Null on the source side.")
    external_bet_id: str | None = None
    origin: Literal["manual", "sync", "source"] = Field(
        description=(
            "manual: entered by hand in OddVex. sync: imported into OddVex. source: what "
            "the sync source last sent for this bet."
        )
    )
    sportsbook: str
    placed_at: datetime
    settled_at: datetime | None = None
    status: Literal["pending", "settled"]
    result: str | None = None
    settled_by: str | None = Field(
        default=None, description="OddVex side only: user, auto, or null for an import."
    )
    stake: float
    payout: float | None = None
    profit: float | None = Field(default=None, description="OddVex side only, as stored.")
    leg_count: int
    first_selection: str


class InboxSideOut(BaseModel):
    summary: str = Field(description="One plain sentence about what this side recorded.")
    as_of: datetime | None = Field(
        default=None,
        description=(
            "Source side: when the source last sent this bet (the comparison is against "
            "the source as of this time)."
        ),
    )
    bets: list[InboxBetOut]


class InboxExceptionOut(BaseModel):
    id: str = Field(description="Deterministic: the same exception keeps the same id.")
    kind: InboxKind
    title: str
    connection_id: str | None = Field(
        default=None, description="The sync account; null once it has been disconnected."
    )
    connection_label: str
    dates: DateRangeOut | None = Field(default=None, description="Gap: the dates not imported.")
    source: InboxSideOut
    oddvex: InboxSideOut
    actions: list[InboxAction]
    correction_text: str | None = Field(
        default=None, description="What a correction does, or null when only dismiss is offered."
    )
    dismiss_text: str


class InboxAccountOut(BaseModel):
    connection_id: str
    label: str
    provider_name: str
    is_mock: bool
    last_synced_at: datetime | None = None
    bet_count: int
    compared_bets: int = Field(
        description=(
            "How many of this account's imported bets the source has settled, by its stored "
            "copy of what the source sent: only those have their grading compared. A bet the "
            "source still shows as open, or with no stored copy (imported while the inbox "
            "was off), is not compared."
        )
    )
    source_open_bets: int = Field(
        description=(
            "How many of this account's imported bets the source still showed as open at the "
            "last import, so are not compared yet."
        ),
    )
    comparison_note: str = Field(
        description=(
            "Plain sentences about this account's imported bets: how many were compared "
            "with what the source sent, and why the others were not. Show it as it is."
        ),
    )
    imports_succeeded: int
    imports_failed: int
    coverage_state: CoverageState = Field(
        description=(
            "checked: every import recorded the dates it brought in completely. partial: "
            "at least one did not, so no gap up to `unchecked_until` can be shown. none: "
            "no import recorded its dates, so gaps cannot be checked."
        )
    )
    unchecked_until: date | None = Field(
        default=None, description="partial: gaps up to this date cannot be checked."
    )
    coverage: list[DateRangeOut] = Field(
        description="The dates imported completely, newest first (at most 50)."
    )
    coverage_total: int = Field(description="How many date ranges there are in all.")
    coverage_note: str = Field(description="One plain sentence about the dates imported.")
    last_run: SyncRunOut | None = None


class InboxCountsOut(BaseModel):
    gap: int
    duplicate: int
    grading: int


class InboxOut(BaseModel):
    accounts: list[InboxAccountOut]
    imported_bets: int = Field(description="Your imported bets, from every account.")
    compared_bets: int = Field(
        description=(
            "Of those, how many the source has settled, by the stored copy of what it sent: "
            "only those have their grading compared."
        )
    )
    source_open_bets: int = Field(
        description=(
            "Imported bets the source still showed as open at the last import from their "
            "account: not compared yet; an import that brings the source's result compares "
            "them."
        ),
    )
    awaiting_bets: int = Field(
        description=(
            "Imported bets of a connected account with no stored copy of what the source "
            "sent (imported while the inbox was off): compared if an import from their "
            "account brings them in again."
        ),
    )
    kept_bets: int = Field(
        description=(
            "Imported bets kept when their account was disconnected, and not compared: no "
            "import can bring what the source sent for them."
        ),
    )
    kept_compared_bets: int = Field(
        description=(
            "Of `compared_bets`, those kept when their account was disconnected: compared "
            "with the last copy the source sent, which no import can update."
        ),
    )
    summary: str = Field(
        description=(
            "Plain sentences about how many imported bets were compared for grading and why "
            "the others were not. Show it when `exceptions` is empty: it never says more than "
            "was compared, and promises a later comparison only where an import can bring one."
        )
    )
    counts: InboxCountsOut = Field(description="Open exceptions by kind, whatever `kind` asks.")
    total: int = Field(description="Open exceptions matching `kind`.")
    limit: int
    offset: int
    exceptions: list[InboxExceptionOut]


class InboxShownOut(BaseModel):
    title: str
    source: InboxSideOut
    oddvex: InboxSideOut


class InboxChangeOut(BaseModel):
    before: InboxBetOut
    after: InboxBetOut | None = Field(description="Null when the bet was removed.")


class InboxResolutionOut(BaseModel):
    id: str
    exception_id: str
    kind: InboxKind
    action: InboxAction
    bet_id: str | None = None
    other_bet_id: str | None = None
    connection_id: str | None = None
    shown: InboxShownOut = Field(description="The exception as you saw it when you acted.")
    change: InboxChangeOut | None = Field(
        default=None, description="For a correction: your record before and after."
    )
    created_at: datetime
    reverted_at: datetime | None = None
    can_revert: bool
    tags_restored: int | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description=(
            "Bet tags (F15): after undoing the removal of a bet that carried tags, how many "
            "were put back (a tag deleted since is not). Absent otherwise."
        ),
        json_schema_extra=number("tally", reason="A count of the links put back; no calculation."),
    )


class InboxResolutionPageOut(BaseModel):
    items: list[InboxResolutionOut]
    total: int
    limit: int
    offset: int


class ExportSourceRecordOut(BaseModel):
    """Account export: what the sync source last sent for one imported bet, as stored."""

    bet_id: str
    connection_id: str | None = None
    external_bet_id: str
    sportsbook: str
    placed_at: datetime
    first_selection: str
    status: str
    result: str | None = None
    stake: str = Field(description="As stored, in dollars with two places.")
    payout: str | None = Field(default=None, description="As stored, or null.")
    settled_at: datetime | None = None
    leg_results: list[str | None]
    run_id: str | None = None
    seen_at: datetime


class ExportInboxResolutionOut(BaseModel):
    """Account export: one inbox correction or dismissal, with what undoing it needs
    (``restore``: for a removed duplicate, the whole bet)."""

    id: str
    exception_id: str
    kind: str
    action: str
    bet_id: str | None = None
    other_bet_id: str | None = None
    connection_id: str | None = None
    shown: dict[str, Any]
    change: dict[str, Any] | None = None
    restore: dict[str, Any] | None = None
    created_at: datetime
    reverted_at: datetime | None = None
