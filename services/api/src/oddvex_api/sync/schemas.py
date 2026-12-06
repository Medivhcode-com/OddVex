from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class SyncProviderOut(BaseModel):
    key: str
    name: str
    description: str
    is_mock: bool
    requires_credentials: bool


class SyncConnectionCreate(BaseModel):
    provider: str = Field(default="mock", max_length=40)
    label: str | None = Field(default=None, min_length=1, max_length=120)
    simulate_failures: int = Field(
        default=0,
        ge=0,
        le=20,
        description=(
            "Mock provider only: how many upcoming fetch attempts fail with a retryable "
            "error. Lets clients and tests exercise the failure path."
        ),
    )


class SyncRunOut(BaseModel):
    id: str
    connection_id: str
    status: Literal["running", "succeeded", "failed"]
    attempts: int
    fetched_count: int
    imported_count: int
    duplicate_count: int = Field(description="Bets skipped because they were already imported.")
    retryable: bool = Field(description="For failed runs: whether trying again may succeed.")
    error_message: str | None = Field(
        default=None,
        description=(
            "For a failed run: what went wrong. For a succeeded run that left bets out: "
            "how many and why, for example because the account already held the most bets "
            "it can (`ODDVEX_MAX_BETS_PER_USER`) or because the provider sent a price, "
            "stake or amount that cannot be recorded. The number left out is also "
            "`fetched_count - imported_count - duplicate_count`. Null otherwise."
        ),
    )
    started_at: datetime
    finished_at: datetime | None = None
    covered_from: date | None = Field(
        default=None,
        description=(
            "Sync inbox (F02): the first UTC date for which this import brought in every bet "
            "the account had. Recorded only while the inbox is on, for a run that left no "
            "bet out and whose provider said; null otherwise."
        ),
    )
    covered_to: date | None = Field(
        default=None, description="Sync inbox (F02): the last such date, inclusive."
    )


class SyncConnectionOut(BaseModel):
    id: str
    provider: str
    provider_name: str
    is_mock: bool
    status: Literal["active"]
    label: str
    created_at: datetime
    last_synced_at: datetime | None = None
    bet_count: int = Field(description="Bets currently linked to this connection.")
    last_run: SyncRunOut | None = None


class SyncConnectionDeleteOut(BaseModel):
    deleted: Literal[True]
    bets_deleted: int
    bets_kept: int
