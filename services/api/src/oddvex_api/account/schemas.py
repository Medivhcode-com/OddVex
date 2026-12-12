from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from ..alerts.schemas import AlertRuleOut
from ..auth.schemas import UserOut
from ..bets.schemas import ExportedBetOut
from ..bettags.schemas import ExportBetTagLinkOut, ExportBetTagOut
from ..community.schemas import CommunityExportOut
from ..inbox.schemas import ExportInboxResolutionOut, ExportSourceRecordOut
from ..notifications.schemas import (
    NotificationOut,
    NotificationPreferencesOut,
    StakeReminderOut,
)
from ..profile.schemas import ProfileSettingsExportOut
from ..records.schemas import ExportedStatementOut
from ..sync.schemas import SyncConnectionOut, SyncRunOut
from ..watchlist.schemas import WatchlistItemOut


class ExportAuditEntryOut(BaseModel):
    id: str
    created_at: datetime
    action: str
    entity_type: str | None = None
    entity_id: str | None = None
    ip: str | None = None
    request_id: str | None = None
    details: dict[str, Any] | None = None


class ExportGrantOut(BaseModel):
    """Something an administrator gave the account (P0.3). No administrator id."""

    key: str = Field(description="premium, pro, pass, or a one-time unlock such as records_unlock.")
    league: str | None = Field(default=None, description="The league of a pass.")
    starts_at: datetime
    ends_at: datetime | None = Field(default=None, description="Exclusive. Null: no end.")
    created_at: datetime
    revoked_at: datetime | None = None


class ExportEntitlementUseOut(BaseModel):
    """Uses counted against a capped allowance (F01: Check My Bet's free daily checks):
    one row per feature, for the last day the account used it."""

    feature: str
    window_start: datetime = Field(description="The start of the day (UTC) counted.")
    used: int = Field(description="Uses counted that day.")


class AccountExportOut(BaseModel):
    """Everything OddVex stores about one account. Never contains the password hash."""

    exported_at: datetime
    format_version: int = Field(default=1, description="Version of this document's layout.")
    user: UserOut
    bets: list[ExportedBetOut]
    watchlist: list[WatchlistItemOut]
    sync_connections: list[SyncConnectionOut]
    sync_runs: list[SyncRunOut]
    audit_log: list[ExportAuditEntryOut] = Field(
        description="Your own audit entries, oldest first, including this export."
    )
    alerts: list[AlertRuleOut] = Field(default_factory=list, description="Your alert rules.")
    notifications: list[NotificationOut] = Field(
        default_factory=list, description="Your notifications, oldest first."
    )
    notification_preferences: NotificationPreferencesOut | None = None
    stake_reminder: StakeReminderOut | None = Field(
        default=None, description="Your weekly staking reminder and this week's total."
    )
    community: CommunityExportOut | None = Field(
        default=None,
        description=(
            "Your community data: profile, picks, comments, who you follow, likes, blocks "
            "and reports you made. Added later; optional for older clients."
        ),
    )
    entitlement_grants: list[ExportGrantOut] = Field(
        default_factory=list,
        description=(
            "What an administrator has given the account (Premium, Pro or a pass), revoked "
            "and ended ones included, oldest first. Added later; older clients ignore it."
        ),
    )
    profile_settings: ProfileSettingsExportOut | None = Field(
        default=None,
        description=(
            "Your profile settings as stored: state, sportsbooks held, odds format, unit "
            "size, display mode, and the Quiet Mode and Plan Mode state. Null when you "
            "have set none. Added later; optional for older clients."
        ),
    )
    entitlement_uses: list[ExportEntitlementUseOut] = Field(
        default_factory=list,
        description=(
            "Uses counted against a capped allowance, such as Check My Bet's free daily "
            "checks: one row per feature. Added later; older clients ignore it."
        ),
    )
    sync_inbox_resolutions: list[ExportInboxResolutionOut] | None = Field(
        default=None,
        description=(
            "Sync inbox (F02): every correction and dismissal you confirmed, oldest first, "
            "with what undoing it needs. Null when there is none. Added later; optional "
            "for older clients."
        ),
    )
    sync_source_records: list[ExportSourceRecordOut] | None = Field(
        default=None,
        description=(
            "Sync inbox (F02): what the sync source last sent for each imported bet. "
            "Null when there is none. Added later; optional for older clients."
        ),
    )
    records_statements: list[ExportedStatementOut] = Field(
        default_factory=list,
        description=(
            "Statements and tracker files you imported into the records pack, each with its "
            "lines as stored, oldest first. Empty if you imported none. Added later; older "
            "clients ignore it."
        ),
    )
    bet_tags: list[ExportBetTagOut] | None = Field(
        default=None,
        description=(
            "Bet tags (F15): your tags in name order, each with its bulk rules. Null when "
            "you have no tag. Added later; optional for older clients."
        ),
    )
    bet_tag_links: list[ExportBetTagLinkOut] | None = Field(
        default=None,
        description=(
            "Bet tags (F15): which of your bets carries which tag, and how it was given "
            "(hand, rule or import). Null when you have no tag. Added later; optional for "
            "older clients."
        ),
    )
