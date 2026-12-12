"""ORM models.

Canonical sports entities (leagues, teams, events, odds) are served straight
from the provider and are referenced by string id only (``bet_legs.event_id`` is
deliberately not a foreign key). The snapshot archive (P0.1, at the end of this
module) keeps an append-only record of what the provider said: ``odds_snapshots``
keyed on ``(provider, event_id, market, sportsbook_id, captured_at)``, with the
same provenance columns the provider contract already carries, and its siblings
for events, prop offers and lineup or news status.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    DDL,
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    false,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from ..textnorm import fold, user_search_key
from .base import Base, UTCDateTime, new_id, utcnow

MONEY = Numeric(14, 2)
ODDS = Numeric(16, 6)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(80), default="")
    role: Mapped[str] = mapped_column(String(16), default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    age_confirmed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    #: Bumped on every password change. Access tokens carry the value they were issued
    #: under (claim ``ver``); a token with another value is rejected.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    password_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: free | premium. Only an administrator can change it; there is no purchase route.
    plan: Mapped[str] = mapped_column(String(16), default="free", server_default="free")
    #: active | suspended. A suspended user cannot log in and their tokens are rejected.
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: Folded email and display name (``textnorm.user_search_key``), kept in step by a
    #: mapper event below. The admin user search matches against it.
    search_key: Mapped[str | None] = mapped_column(String(1024))

    bets: Mapped[list[Bet]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    sync_connections: Mapped[list[SyncConnection]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    watchlist_items: Mapped[list[WatchlistItem]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    alert_rules: Mapped[list[AlertRule]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    notifications: Mapped[list[Notification]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    notification_preferences: Mapped[NotificationPreference | None] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    stake_reminder: Mapped[StakeReminder | None] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    profile_settings: Mapped[ProfileSettings | None] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    email_tokens: Mapped[list[EmailToken]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    outbox_emails: Mapped[list[EmailOutbox]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    entitlement_grants: Mapped[list[EntitlementGrant]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    entitlement_uses: Mapped[list[EntitlementUse]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None


class Bet(Base):
    __tablename__ = "bets"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "external_provider", "external_bet_id", name="uq_bets_user_external"
        ),
        Index("ix_bets_user_status", "user_id", "status"),
        Index("ix_bets_user_placed_at", "user_id", "placed_at"),
        # One bet per user and client request id: a repeated ``POST /v1/bets`` finds the
        # first bet instead of storing a second. A unique index, not a table constraint,
        # so the migration can add it to an existing SQLite table without rebuilding it.
        # Rows without an id (NULL) never collide.
        Index("uq_bets_user_client_request", "user_id", "client_request_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    bet_type: Mapped[str] = mapped_column(String(16))
    #: "pending" or "settled".
    status: Mapped[str] = mapped_column(String(16), default="pending")
    #: won | lost | push | void | half_won | half_lost | cashout once settled.
    result: Mapped[str | None] = mapped_column(String(16))
    sport: Mapped[str] = mapped_column(String(32), default="unknown")
    sportsbook: Mapped[str] = mapped_column(String(80))
    #: ``textnorm.fold(sportsbook)``, kept in step by a mapper event below. The
    #: case-insensitive sportsbook filter compares against it.
    sportsbook_key: Mapped[str | None] = mapped_column(String(255))
    stake: Mapped[Decimal] = mapped_column(MONEY)
    odds_decimal: Mapped[Decimal] = mapped_column(ODDS)
    #: "legs" when the price is the product of the legs, "override" when supplied by the user.
    odds_source: Mapped[str] = mapped_column(String(16), default="legs")
    payout: Mapped[Decimal | None] = mapped_column(MONEY)
    profit: Mapped[Decimal | None] = mapped_column(MONEY)
    notes: Mapped[str | None] = mapped_column(Text)
    placed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: "user" (manual settle) or "auto" (graded from final scores). Null for pending bets
    #: and for bets that arrived already settled from a sync import.
    settled_by: Mapped[str | None] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16), default="manual")
    sync_connection_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("sync_connections.id", ondelete="SET NULL"), index=True
    )
    external_provider: Mapped[str | None] = mapped_column(String(40))
    external_bet_id: Mapped[str | None] = mapped_column(String(120))
    #: Chosen by the client for one ``POST /v1/bets`` and sent again when it retries.
    #: Null for imported bets and for bets created without one. Not the sync key above.
    client_request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    #: Calculation provenance (P0.2): the record of the computation that wrote
    #: ``odds_decimal`` (only when priced from the legs) and of the one that wrote
    #: ``payout`` and ``profit`` (``provenance/records.py``). NULL when the flag was off at
    #: the write, and for every bet written before P0.2. Deferred: a default read never
    #: selects them.
    price_record: Mapped[dict[str, Any] | None] = mapped_column(JSON, deferred=True)
    settle_record: Mapped[dict[str, Any] | None] = mapped_column(JSON, deferred=True)

    user: Mapped[User] = relationship(back_populates="bets")
    legs: Mapped[list[BetLeg]] = relationship(
        back_populates="bet",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BetLeg.position",
        lazy="selectin",
    )


class BetLeg(Base):
    __tablename__ = "bet_legs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    bet_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("bets.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    selection: Mapped[str] = mapped_column(String(200))
    market: Mapped[str] = mapped_column(String(40))
    league: Mapped[str | None] = mapped_column(String(32))
    event_id: Mapped[str | None] = mapped_column(String(64), index=True)
    event_label: Mapped[str | None] = mapped_column(String(200))
    line: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    #: Structured selection: home | away | draw | over | under. With ``event_id``, ``market``
    #: and (for spread/total) ``line`` it makes the leg gradeable from a final score.
    outcome_key: Mapped[str | None] = mapped_column(String(16))
    odds_decimal: Mapped[Decimal] = mapped_column(ODDS)
    closing_odds_decimal: Mapped[Decimal | None] = mapped_column(ODDS)
    closing_opposite_odds_decimal: Mapped[Decimal | None] = mapped_column(ODDS)
    #: won | lost | push | void | half_won | half_lost once graded.
    result: Mapped[str | None] = mapped_column(String(16))

    bet: Mapped[Bet] = relationship(back_populates="legs")


class SyncConnection(Base):
    __tablename__ = "sync_connections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="active")
    label: Mapped[str] = mapped_column(String(120))
    #: Opaque provider state (cursor, mock failure counters). Never credentials.
    provider_state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    disconnected_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    user: Mapped[User] = relationship(back_populates="sync_connections")
    runs: Mapped[list[SyncImportRun]] = relationship(
        back_populates="connection", cascade="all, delete-orphan", passive_deletes=True
    )


class SyncImportRun(Base):
    __tablename__ = "sync_import_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    connection_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("sync_connections.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="running")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    fetched_count: Mapped[int] = mapped_column(Integer, default=0)
    imported_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    retryable: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: Sync inbox (F02): the first and last UTC date (inclusive) for which this import
    #: brought in every bet the source had. Written only while ``sync_inbox`` is on, for a
    #: succeeded run that left no bet out and whose provider reported its dates; NULL
    #: otherwise, and for every run made before F02 (``inbox/capture.py``).
    covered_from: Mapped[date | None] = mapped_column(Date)
    covered_to: Mapped[date | None] = mapped_column(Date)

    connection: Mapped[SyncConnection] = relationship(back_populates="runs")


class SyncSourceRecord(Base):
    """Sync inbox (F02): what the sync source last said about one imported bet.

    One row per imported bet, written by ``inbox/capture.py`` during an import while the
    ``sync_inbox`` flag is on. It is the "source" side of an inbox exception; nothing here
    is ever copied onto the bet except through a correction the user confirms.
    """

    __tablename__ = "sync_source_records"

    bet_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("bets.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: Informational, not a foreign key: the row stays when a disconnect keeps the bets.
    connection_id: Mapped[str | None] = mapped_column(String(32))
    external_bet_id: Mapped[str] = mapped_column(String(120))
    sportsbook: Mapped[str] = mapped_column(String(80))
    placed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    first_selection: Mapped[str] = mapped_column(String(200))
    #: "pending" or "settled".
    status: Mapped[str] = mapped_column(String(16))
    result: Mapped[str | None] = mapped_column(String(16))
    stake: Mapped[Decimal] = mapped_column(MONEY)
    payout: Mapped[Decimal | None] = mapped_column(MONEY)
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: One entry per source leg (1 to 20): a leg result or null.
    leg_results: Mapped[list[str | None]] = mapped_column(JSON)
    run_id: Mapped[str | None] = mapped_column(String(32))
    seen_at: Mapped[datetime] = mapped_column(UTCDateTime)


class CompactJSON(TypeDecorator[Any]):
    """Sync inbox (F02): JSON kept as compact UTF-8 text.

    The ``JSON`` type is written with ``json.dumps``' defaults (``make_engine`` sets no
    serializer), which escapes every character outside ASCII: a 4-byte character takes 12
    bytes. A copy of a bet holds user text (selections, labels, notes), so the inbox's
    copies are stored as text with ``ensure_ascii=False`` and no spaces, as ``restore``
    is. Nothing else changes: the column reads back as the same Python value.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)

    def process_result_value(self, value: Any, dialect: Dialect) -> Any:
        return json.loads(value) if value is not None else None


class SyncInboxResolution(Base):
    """Sync inbox (F02): one confirmed correction or dismissal, and what undoing it needs."""

    __tablename__ = "sync_inbox_resolutions"
    __table_args__ = (
        Index("ix_sync_inbox_resolutions_user_created", "user_id", "created_at"),
        Index("ix_sync_inbox_resolutions_user_exception", "user_id", "exception_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"))
    exception_id: Mapped[str] = mapped_column(String(48))
    #: gap | duplicate | grading
    kind: Mapped[str] = mapped_column(String(16))
    #: correct | dismiss
    action: Mapped[str] = mapped_column(String(16))
    bet_id: Mapped[str | None] = mapped_column(String(32))
    other_bet_id: Mapped[str | None] = mapped_column(String(32))
    connection_id: Mapped[str | None] = mapped_column(String(32))
    #: The exception as the user saw it: title, both sides and their sentences.
    shown: Mapped[dict[str, Any]] = mapped_column(CompactJSON)
    #: For a correction: ``{"before": bet, "after": bet or null}`` (display only).
    change: Mapped[dict[str, Any] | None] = mapped_column(CompactJSON)
    #: Compact JSON: exactly what an undo needs. NULL for a dismissal and once undone.
    restore: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    reverted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class WatchlistItem(Base):
    """A team, player or event a user follows. ``ref_id`` is a provider id, not a foreign key."""

    __tablename__ = "watchlist_items"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "ref_id", name="uq_watchlist_items_user_kind_ref"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: team | player | event
    kind: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[str] = mapped_column(String(64))
    #: Display name captured when the item was added, so it survives the provider dropping it.
    label: Mapped[str] = mapped_column(String(200))
    league: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    user: Mapped[User] = relationship(back_populates="watchlist_items")


class AlertRule(Base):
    """A condition a user wants to be notified about. Ids are provider ids, not foreign keys."""

    __tablename__ = "alert_rules"
    __table_args__ = (Index("ix_alert_rules_user_state", "user_id", "state"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: price_at_least | line_move | game_start | game_final
    kind: Mapped[str] = mapped_column(String(24))
    #: active | triggered | expired | paused
    state: Mapped[str] = mapped_column(String(16), default="active")
    event_id: Mapped[str | None] = mapped_column(String(64))
    team_id: Mapped[str | None] = mapped_column(String(64))
    market: Mapped[str | None] = mapped_column(String(16))
    outcome_key: Mapped[str | None] = mapped_column(String(16))
    line: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    #: price_at_least: the price to reach, as decimal odds.
    threshold_decimal: Mapped[Decimal | None] = mapped_column(ODDS)
    #: line_move: points the consensus line has to move, and where it started.
    min_move: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    baseline_line: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    #: game_start: how long before the start to notify.
    minutes_before: Mapped[int | None] = mapped_column(Integer)
    #: Team-scoped rules: event ids already handled (notified, or already final when the
    #: rule was created or resumed), so each game is notified at most once.
    fired_event_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    #: Bumped each time a triggered rule is re-armed; part of the notification dedupe key.
    arm_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: Display name of the event or team captured at creation.
    label: Mapped[str] = mapped_column(String(200))
    league: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    triggered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    user: Mapped[User] = relationship(back_populates="alert_rules")


class Notification(Base):
    """An in-app notification. ``dedupe_key`` makes creation idempotent per user."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_dedupe_key"),
        Index("ix_notifications_user_created_at", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: price_alert | line_move | game_start | game_final | bet_settled | sync_finished |
    #: stake_reminder | new_follower | pick_comment | pick_graded
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    href: Mapped[str | None] = mapped_column(String(300))
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    #: The alert rule that produced it, if any. Kept as a plain id (the rule id is also part
    #: of ``dedupe_key``) so deleting a rule never touches notifications already delivered.
    rule_id: Mapped[str | None] = mapped_column(String(32), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    user: Mapped[User] = relationship(back_populates="notifications")


class NotificationPreference(Base):
    """Per-user notification switches. No row means every kind is enabled."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: Notification kinds switched off for in-app delivery.
    in_app_disabled: Mapped[list[str]] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="notification_preferences")


class StakeReminder(Base):
    """A user's weekly staking reminder threshold. A reminder, never a limit."""

    __tablename__ = "stake_reminders"

    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: Null means the reminder is off.
    weekly_stake_threshold: Mapped[Decimal | None] = mapped_column(MONEY)
    #: Monday (UTC) of the last week a reminder was created for; one reminder per week.
    last_reminded_week: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="stake_reminder")


class ProfileSettings(Base):
    """A user's profile settings (P0.4): at most one row per account, created at the
    first write. A user with no row has the column defaults at ``version`` 0.

    Only ``profile/service.py`` writes this table. ``state`` is ``'unknown'`` or a state
    code; unknown is a stored value, never a guess. Quiet Mode has two independent slots,
    one per source (the user's own break, and a quiet a plan started): a write to one
    never touches the other, and the user is quiet while either is in effect.
    """

    __tablename__ = "profile_settings"

    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(8), default="unknown", server_default="unknown")
    #: Provider sportsbook keys, at most 20, in provider order.
    books_held: Mapped[list[str]] = mapped_column(JSON, default=list)
    #: american | decimal | implied_probability; null until the user chooses one, so a
    #: row created by another setting never stands for a choice nobody made.
    odds_format: Mapped[str | None] = mapped_column(String(24))
    #: US dollars. Null means not set.
    unit_size: Mapped[Decimal | None] = mapped_column(MONEY)
    display_mode: Mapped[str] = mapped_column(
        String(16), default="standard", server_default="standard"
    )
    quiet_user_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    quiet_user_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: Null while the slot is on: until it is ended.
    quiet_user_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    quiet_plan_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    quiet_plan_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    quiet_plan_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: off | on. Plan Mode (F23) is switched on for the user.
    plan_mode: Mapped[str] = mapped_column(String(8), default="off", server_default="off")
    #: Dollar View (F06): restate prices as dollars per $100. Set only while the
    #: ``dollar_view`` flag is on; kept (and exported) after it is turned off.
    dollar_view: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: Plus 1 on every write that changes something; clients keep the newer document.
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    user: Mapped[User] = relationship(back_populates="profile_settings")


class FeatureFlag(Base):
    """A stored override of a feature flag. No row means the in-code default applies."""

    __tablename__ = "feature_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class EmailToken(Base):
    """A single-use, expiring token sent by email. Only its SHA-256 hash is stored."""

    __tablename__ = "email_tokens"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: verify_email | password_reset
    purpose: Mapped[str] = mapped_column(String(24))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    user: Mapped[User] = relationship(back_populates="email_tokens")


class EmailOutbox(Base):
    """An email the app would have sent. Nothing in this table is ever delivered.

    ``body_text`` and ``dev_link`` contain the link (and so the token) outside production
    only, so local and automated tests can finish the flow. In production the link is
    withheld from both columns.
    """

    __tablename__ = "email_outbox"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    to_email: Mapped[str] = mapped_column(String(320), index=True)
    #: verify_email | password_reset
    template: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(200))
    body_text: Mapped[str] = mapped_column(Text)
    dev_link: Mapped[str | None] = mapped_column(String(600))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)

    user: Mapped[User] = relationship(back_populates="outbox_emails")


class AuditLog(Base):
    """Append-only audit trail.

    ``user_id`` is intentionally not a foreign key so entries survive account
    deletion. An entry holds the opaque user id, the action, the item acted on
    (``entity_type``, ``entity_id``), the request id, the client IP address and
    ``details``; never the email address.
    """

    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)


# ------------------------------------------------------------------ community
class CommunityProfile(Base):
    """An opt-in public identity. Without a public one a user cannot post and is not listed.

    The handle is the only identifier other users ever see: never the email, the display
    name or the user id.
    """

    __tablename__ = "community_profiles"

    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: 3 to 20 characters of ``[a-z0-9_]``, stored lower-case, so unique means unique
    #: whatever the case typed.
    handle: Mapped[str] = mapped_column(String(20), unique=True)
    bio: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    #: visible | hidden | removed. Anything but ``visible`` was set by a moderator.
    moderation_status: Mapped[str] = mapped_column(
        String(16), default="visible", server_default="visible"
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class CommunityPick(Base):
    """A structured selection posted before the event and graded from the final score.

    There is no stake, no unit size and no confidence rating. ``price_decimal`` is the
    best open, non-stale price the server saw when the pick was posted.
    """

    __tablename__ = "community_picks"
    __table_args__ = (
        UniqueConstraint("user_id", "event_id", "market", name="uq_community_picks_user_event"),
        Index("ix_community_picks_posted_at", "posted_at"),
        Index("ix_community_picks_status_start", "status", "event_start_time"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: Provider ids and labels captured at creation. Not foreign keys.
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    league: Mapped[str] = mapped_column(String(32))
    event_label: Mapped[str] = mapped_column(String(200))
    selection: Mapped[str] = mapped_column(String(200))
    event_start_time: Mapped[datetime] = mapped_column(UTCDateTime)
    #: moneyline | spread | total
    market: Mapped[str] = mapped_column(String(16))
    #: home | away | draw | over | under
    outcome_key: Mapped[str] = mapped_column(String(16))
    line: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    price_decimal: Mapped[Decimal] = mapped_column(ODDS)
    #: The sportsbook that offered ``price_decimal`` (key and display name).
    sportsbook_key: Mapped[str] = mapped_column(String(64))
    sportsbook_name: Mapped[str] = mapped_column(String(80))
    analysis: Mapped[str | None] = mapped_column(Text)
    posted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    #: pending | graded | void (the provider dropped the event before a final score).
    status: Mapped[str] = mapped_column(String(16), default="pending")
    #: won | lost | push once graded.
    result: Mapped[str | None] = mapped_column(String(16))
    graded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    home_score: Mapped[int | None] = mapped_column(Integer)
    away_score: Mapped[int | None] = mapped_column(Integer)
    #: visible | hidden | removed. Anything but ``visible`` was set by a moderator.
    moderation_status: Mapped[str] = mapped_column(
        String(16), default="visible", server_default="visible"
    )


class CommunityComment(Base):
    __tablename__ = "community_comments"
    __table_args__ = (Index("ix_community_comments_pick_created", "pick_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    pick_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("community_picks.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: Plain text, stored exactly as sent. Clients escape it when they render it.
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    moderation_status: Mapped[str] = mapped_column(
        String(16), default="visible", server_default="visible"
    )


class CommunityFollow(Base):
    __tablename__ = "community_follows"

    follower_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    followed_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CommunityLike(Base):
    __tablename__ = "community_likes"

    pick_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("community_picks.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CommunityBlock(Base):
    __tablename__ = "community_blocks"

    blocker_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    blocked_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CommunityReport(Base):
    """A user's report of a pick, a comment or a profile, for a moderator to resolve."""

    __tablename__ = "community_reports"
    __table_args__ = (Index("ix_community_reports_status_created", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    reporter_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: pick | comment | profile
    target_type: Mapped[str] = mapped_column(String(16))
    #: The pick id, the comment id, or the handle as it was when the profile was reported.
    target_id: Mapped[str] = mapped_column(String(32))
    #: Who posted the reported content. The report goes when that account is deleted,
    #: because the content goes with it.
    target_user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: spam | harassment | inducement_to_bet | misleading_claims | personal_information | other
    reason: Mapped[str] = mapped_column(String(32))
    details: Mapped[str | None] = mapped_column(Text)
    #: open | resolved
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The administrator who resolved it. A plain id, like ``audit_log.user_id``.
    resolved_by: Mapped[str | None] = mapped_column(String(32))
    #: dismiss | hide_content | remove_content | suspend_author | restore_content
    resolution_action: Mapped[str | None] = mapped_column(String(24))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    #: A copy of what was reported, taken when the report was made, so a moderator can
    #: judge it after its author deleted or edited it: the pick's analysis, the comment's
    #: body or the profile's bio, and for a pick "selection (event)", for a profile
    #: "@handle". Null on reports made before this was stored. It goes with the report,
    #: that is with the reporter's or the author's account.
    target_text_snapshot: Mapped[str | None] = mapped_column(Text)
    target_summary_snapshot: Mapped[str | None] = mapped_column(Text)


class CommunityReservedHandle(Base):
    """A community handle nobody can take: the handle of an account that was deleted while
    it was suspended. Only the handle and the date; nothing that names the account, its
    email address or the reason."""

    __tablename__ = "community_reserved_handles"

    #: Stored lower-case, like ``community_profiles.handle``.
    handle: Mapped[str] = mapped_column(String(20), primary_key=True)
    reserved_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ------------------------------------------------------- entitlement keys (P0.3)
class Organization(Base):
    """Who an organisation (b2b) key belongs to: a name and nothing else. Created by an
    administrator. It holds no user data and belongs to no account."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    #: ``textnorm.fold(name)``: two names that differ only by case or spacing are one name.
    name_key: Mapped[str] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    #: The administrator's id. A plain id, like ``audit_log.user_id``.
    created_by: Mapped[str] = mapped_column(String(32))


class OrganizationKey(Base):
    """One key of an organisation. Only the SHA-256 of the secret is stored; the secret
    is shown once, when the key is issued."""

    __tablename__ = "organization_keys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    secret_hash: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(32))
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: The administrator who revoked the key, like ``entitlement_grants.revoked_by``.
    revoked_by: Mapped[str | None] = mapped_column(String(32))


class EntitlementGrant(Base):
    """Something an administrator gave: ``premium``, ``pro`` or a one-league ``pass`` to
    an account, or ``b2b`` to an organisation. Read only while the ``entitlement_keys``
    flag is on. There is no purchase behind a row and no price on it."""

    __tablename__ = "entitlement_grants"
    __table_args__ = (
        CheckConstraint("(user_id IS NULL) <> (organization_id IS NULL)", name="one_holder"),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ends_after_start"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    organization_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    #: premium | pro | pass (an account) or b2b (an organisation). Checked by the API, not
    #: by the database; the resolver ignores a key it does not know.
    key: Mapped[str] = mapped_column(String(16))
    #: The league of a pass. Null for every other key.
    league: Mapped[str | None] = mapped_column(String(32))
    #: Inclusive.
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime)
    #: Exclusive. Null means no end. A pass always has one.
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(32))
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_by: Mapped[str | None] = mapped_column(String(32))

    user: Mapped[User | None] = relationship(back_populates="entitlement_grants")


class EntitlementUse(Base):
    """How much of a capped allowance an account has used in the current window (F01:
    Check My Bet's free daily checks). One row per account and capped feature, updated in
    place by ``entitlements/uses.py``; written only for a caller with a numeric limit, so
    nothing is written while ``premium_gating`` is off. Deleted with the account."""

    __tablename__ = "entitlement_uses"
    __table_args__ = (CheckConstraint("used >= 0", name="used_not_negative"),)

    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: A catalog feature key (``entitlements/catalog.py``).
    feature: Mapped[str] = mapped_column(String(64), primary_key=True)
    #: The start of the window ``used`` counts in (F01: 00:00 UTC of the request's day).
    window_start: Mapped[datetime] = mapped_column(UTCDateTime)
    used: Mapped[int] = mapped_column(Integer)

    user: Mapped[User] = relationship(back_populates="entitlement_uses")


# ------------------------------------------------------------ snapshot archive
#: Archive primary keys: an 8-byte integer, not the 32-character uuid used elsewhere.
#: These are high-volume, append-only tables, and the integer saves about 25 bytes a
#: row plus index space. SQLite needs plain INTEGER for its auto-increment rowid.
ARCHIVE_ID = BigInteger().with_variant(Integer(), "sqlite")


class SnapshotRun(Base):
    """One capture, prune or index-reclaim pass of the snapshot archive (P0.1).

    ``captured_at`` is the provider's clock at capture, shared by every row the pass
    wrote. The stale thresholds in force are stored, because they decide which archived
    quotes count for best price and consensus: a later change of setting never rewrites
    history. Kept at least ``snapshot_keep_days``, and as long as a kept row refers to
    it; never updated.
    """

    __tablename__ = "snapshot_runs"
    __table_args__ = (
        Index("ix_snapshot_runs_kind_provider_captured", "kind", "provider", "captured_at"),
    )

    id: Mapped[int] = mapped_column(ARCHIVE_ID, primary_key=True, autoincrement=True)
    #: odds | props | status | prune | reclaim
    kind: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(40))
    #: synthetic | replay
    data_mode: Mapped[str] = mapped_column(String(16))
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime)
    #: Wall clock, for operators.
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: ok | skipped_full | failed; a prune also writes ``started``, with its cutoffs,
    #: before it deletes anything (``archive/prune.py``).
    status: Mapped[str] = mapped_column(String(16))
    #: Changes when the capture rules change. 1 is the first.
    archive_version: Mapped[int] = mapped_column(Integer)
    stale_pregame_seconds: Mapped[int] = mapped_column(Integer)
    stale_live_seconds: Mapped[int] = mapped_column(Integer)
    events_in_scope: Mapped[int] = mapped_column(Integer, default=0)
    rows_written: Mapped[int] = mapped_column(Integer, default=0)
    rows_unchanged: Mapped[int] = mapped_column(Integer, default=0)
    rows_deleted: Mapped[int] = mapped_column(Integer, default=0)
    #: Prune runs: games whose last capture is before this have been reduced to their kept
    #: captures, or are being reduced by this prune (a ``started`` run). It never moves
    #: back from one prune to the next, whatever the settings.
    prune_cutoff: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: Prune runs: games whose last capture is before this, and capture runs before it
    #: that no kept row refers to, have been removed (the keep horizon). Reads answer
    #: nothing from before it. It never moves back either.
    keep_cutoff: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: A failed pass: the exception's class name only, never data or a message. A
    #: ``reclaim`` run: index names and byte counts (``archive/reclaim.py``).
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class _SnapshotColumns:
    """Columns every archive row carries.

    ``run_id`` holds ``snapshot_runs.id`` but is deliberately not a foreign key: a
    RESTRICT key with no index on this side makes every run deletion scan the archive,
    and an index would cost about 16 MB a day. A run and its rows share one
    ``captured_at``; the prune removes a run only once it is past the keep horizon and
    no row refers to it any more, rows first.
    ``provider`` is the running provider's name: every read filters on it, so replay
    and synthetic rows never mix. ``provider_id`` and ``fetched_at`` are the record's own
    provenance. Rows are never updated (``archive/guard.py``); the only deletions are
    the retention prune (``archive/prune.py``), the same append-only, age-based stance
    as the audit log.
    """

    id: Mapped[int] = mapped_column(ARCHIVE_ID, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(BigInteger)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime)
    provider: Mapped[str] = mapped_column(String(40))
    provider_id: Mapped[str] = mapped_column(String(200))
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ArchivedEvent(_SnapshotColumns, Base):
    """One row per in-scope event per odds capture: the event state staleness depends on.
    These rows are also the coverage record: an event is covered at T by its row from the
    latest successful odds capture at or before T (``archive/view.py``)."""

    __tablename__ = "event_snapshots"
    __table_args__ = (
        UniqueConstraint("provider", "event_id", "captured_at", name="uq_event_snapshots_key"),
        Index("ix_event_snapshots_captured_at", "captured_at"),
    )

    event_id: Mapped[str] = mapped_column(String(64))
    league: Mapped[str] = mapped_column(String(32))
    home_team_id: Mapped[str] = mapped_column(String(64))
    away_team_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    start_time: Mapped[datetime] = mapped_column(UTCDateTime)
    score_home: Mapped[int | None] = mapped_column(Integer)
    score_away: Mapped[int | None] = mapped_column(Integer)
    score_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    period_text: Mapped[str | None] = mapped_column(String(40))
    markets: Mapped[list[str]] = mapped_column(JSON)


class ArchivedOdds(_SnapshotColumns, Base):
    """One book's quote for one market of one event, written only when it changed. A
    quote that disappears gets a tombstone row (``status='unavailable'``, no outcomes)."""

    __tablename__ = "odds_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "event_id",
            "market",
            "sportsbook_id",
            "captured_at",
            name="uq_odds_snapshots_key",
        ),
        Index("ix_odds_snapshots_captured_at", "captured_at"),
    )

    event_id: Mapped[str] = mapped_column(String(64))
    market: Mapped[str] = mapped_column(String(16))
    sportsbook_id: Mapped[str] = mapped_column(String(64))
    #: The provider's status as given: open | suspended | unavailable | closed.
    status: Mapped[str] = mapped_column(String(16))
    last_updated: Mapped[datetime | None] = mapped_column(UTCDateTime)
    #: ``[[key, name, line, price_american], ...]``
    outcomes: Mapped[list[list[Any]]] = mapped_column(JSON)


class ArchivedProp(_SnapshotColumns, Base):
    """One book's offer for one player market of one game, written only when it changed.
    The game is part of the key, so a player with two games in scope (a doubleheader)
    keeps both games' offers. Once a game leaves scope its open offers get tombstones."""

    __tablename__ = "prop_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "player_id",
            "event_id",
            "market",
            "sportsbook_id",
            "captured_at",
            name="uq_prop_snapshots_key",
        ),
        Index("ix_prop_snapshots_event_captured", "event_id", "captured_at"),
        Index("ix_prop_snapshots_captured_at", "captured_at"),
    )

    player_id: Mapped[str] = mapped_column(String(64))
    event_id: Mapped[str] = mapped_column(String(64))
    sportsbook_id: Mapped[str] = mapped_column(String(64))
    market: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))
    last_updated: Mapped[datetime | None] = mapped_column(UTCDateTime)
    line: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    over_american: Mapped[int | None] = mapped_column(Integer)
    under_american: Mapped[int | None] = mapped_column(Integer)


class ArchivedStatus(_SnapshotColumns, Base):
    """A lineup, injury, news or weather status record: a status, a source name and times
    only. No article or headline text is stored, which keeps licensed editorial content
    out of the archive. Filled once a provider exists (P0.5)."""

    __tablename__ = "status_snapshots"
    __table_args__ = (
        Index("ix_status_snapshots_event", "provider", "event_id", "captured_at"),
        Index("ix_status_snapshots_player", "provider", "player_id", "captured_at"),
        Index("ix_status_snapshots_captured_at", "captured_at"),
    )

    event_id: Mapped[str | None] = mapped_column(String(64))
    team_id: Mapped[str | None] = mapped_column(String(64))
    player_id: Mapped[str | None] = mapped_column(String(64))
    #: lineup | injury | news | weather
    kind: Mapped[str] = mapped_column(String(16))
    #: expected | confirmed | out | doubtful | questionable | probable | active | reported
    #: | unknown
    status: Mapped[str] = mapped_column(String(24))
    source: Mapped[str] = mapped_column(String(120))
    reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


#: Every archive table; the guard, the prune and the size check use this list.
ARCHIVE_MODELS: tuple[type[Base], ...] = (
    SnapshotRun,
    ArchivedEvent,
    ArchivedOdds,
    ArchivedProp,
    ArchivedStatus,
)


# ------------------------------------------------------------- open scorecards
class ScorecardSeries(Base):
    """One series of an open scorecard (F12): a signal scored under one version of its
    signal method, its scoring method and the builder's own rules, for one provider. A new
    version of any of them is a new series; rows are never updated or deleted (database
    triggers, :data:`SCORECARD_TRIGGERS`)."""

    __tablename__ = "scorecard_series"
    __table_args__ = (
        UniqueConstraint(
            "signal",
            "provider",
            "signal_version",
            "scoring_version",
            "rules_version",
            name="uq_scorecard_series_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    #: value_flags
    signal: Mapped[str] = mapped_column(String(32))
    #: The running provider's name: synthetic and replay series never mix.
    provider: Mapped[str] = mapped_column(String(32))
    signal_method: Mapped[str] = mapped_column(String(64))
    signal_version: Mapped[int] = mapped_column(Integer)
    scoring_method: Mapped[str] = mapped_column(String(64))
    scoring_version: Mapped[int] = mapped_column(Integer)
    rules_version: Mapped[int] = mapped_column(Integer)
    #: The provider clock of the builder pass that created it.
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ScorecardGame(Base):
    """One game a series considered: the idempotency key and the coverage record. Ids
    are assigned in commit order (the builder's inserts are serialised), so a read
    bounded by one id is one consistent read."""

    __tablename__ = "scorecard_games"
    __table_args__ = (UniqueConstraint("series_id", "event_id", name="uq_scorecard_games_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(Integer, ForeignKey("scorecard_series.id"))
    event_id: Mapped[str] = mapped_column(String(64))
    league: Mapped[str] = mapped_column(String(32))
    home_team_id: Mapped[str] = mapped_column(String(64))
    away_team_id: Mapped[str] = mapped_column(String(64))
    start_time: Mapped[datetime] = mapped_column(UTCDateTime)
    #: scored | archive_pruned | error | no_live_capture | listed_upcoming
    status: Mapped[str] = mapped_column(String(16))
    #: The exception's class name only, for ``error``.
    error: Mapped[str | None] = mapped_column(String(64))
    first_captured_at: Mapped[datetime] = mapped_column(UTCDateTime)
    closing_captured_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    captures_read: Mapped[int] = mapped_column(Integer)
    captures_skipped: Mapped[int] = mapped_column(Integer)
    capture_gaps: Mapped[int] = mapped_column(Integer)
    outcome_checks: Mapped[int] = mapped_column(Integer)
    outcome_abstentions: Mapped[int] = mapped_column(Integer)
    record_count: Mapped[int] = mapped_column(Integer)
    over_cap: Mapped[int] = mapped_column(Integer)
    flag_errors: Mapped[int] = mapped_column(Integer)
    final_home: Mapped[int | None] = mapped_column(Integer)
    final_away: Mapped[int | None] = mapped_column(Integer)
    #: The provider clock.
    scored_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ScorecardRecord(Base):
    """One value flag: its first capture, its comparison with the closing line and its
    result. The columns are copies of the stored record's outputs, written in the same
    insert; ``record`` holds the method, version, computation time, inputs and outputs
    (P0.2's pattern for persisted numbers), so each row can be checked after the archive
    has pruned the quotes."""

    __tablename__ = "scorecard_records"
    __table_args__ = (Index("ix_scorecard_records_series", "series_id", "game_id", "id"),)

    id: Mapped[int] = mapped_column(ARCHIVE_ID, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(Integer, ForeignKey("scorecard_series.id"))
    game_id: Mapped[int] = mapped_column(Integer, ForeignKey("scorecard_games.id"))
    event_id: Mapped[str] = mapped_column(String(64))
    league: Mapped[str] = mapped_column(String(32))
    market: Mapped[str] = mapped_column(String(16))
    outcome_key: Mapped[str] = mapped_column(String(16))
    outcome_name: Mapped[str] = mapped_column(String(80))
    sportsbook_id: Mapped[str] = mapped_column(String(64))
    flagged_at: Mapped[datetime] = mapped_column(UTCDateTime)
    consensus_probability: Mapped[float] = mapped_column(Float)
    edge: Mapped[float] = mapped_column(Float)
    clv: Mapped[float | None] = mapped_column(Float)
    #: no_closing_capture | line_not_quoted_at_close | too_few_books_at_close
    closing_reason: Mapped[str | None] = mapped_column(String(32))
    #: won | lost | push; null without a final score.
    result: Mapped[str | None] = mapped_column(String(8))
    record: Mapped[dict[str, Any]] = mapped_column(JSON)


#: Every scorecard table, in creation order.
SCORECARD_MODELS: tuple[type[Base], ...] = (ScorecardSeries, ScorecardGame, ScorecardRecord)
SCORECARD_TABLES: tuple[str, ...] = ("scorecard_series", "scorecard_games", "scorecard_records")

#: The append-only triggers, by dialect. Migration 0023 creates the same ones; these
#: listeners create them for ``create_all`` (the tests, development).
_PG_FUNCTION = (
    "CREATE OR REPLACE FUNCTION scorecard_append_only() RETURNS trigger LANGUAGE plpgsql "
    "AS $$ BEGIN RAISE EXCEPTION 'scorecard rows are append-only'; END $$;"
)


#: Each scorecard table's unique keys (its primary key first). On SQLite an
#: ``INSERT OR REPLACE`` (or an upsert) that meets one of them deletes the old row without
#: firing a ``DELETE`` trigger (``recursive_triggers`` is off), so a ``BEFORE INSERT``
#: trigger refuses any insert that meets an existing row on one of these keys. A test keeps
#: this equal to the tables' constraints; migration 0023 holds the same keys.
SCORECARD_UNIQUE_KEYS: dict[str, tuple[tuple[str, ...], ...]] = {
    "scorecard_series": (
        ("id",),
        ("signal", "provider", "signal_version", "scoring_version", "rules_version"),
    ),
    "scorecard_games": (("id",), ("series_id", "event_id")),
    "scorecard_records": (("id",),),
}


def _sqlite_meets_a_row(table: str) -> str:
    keys = SCORECARD_UNIQUE_KEYS[table]
    return " OR ".join(
        "(" + " AND ".join(f"{column} = NEW.{column}" for column in key) + ")" for key in keys
    )


def scorecard_triggers(table: str, dialect: str) -> list[str]:
    """The statements that make ``table`` append-only on ``dialect``."""
    if dialect == "postgresql":
        return [
            _PG_FUNCTION,
            f"CREATE TRIGGER trg_{table}_no_change BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION scorecard_append_only();",
            f"CREATE TRIGGER trg_{table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION scorecard_append_only();",
        ]
    if dialect == "sqlite":
        return [
            f"CREATE TRIGGER trg_{table}_no_{verb.lower()} BEFORE {verb} ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'scorecard rows are append-only'); END;"
            for verb in ("UPDATE", "DELETE")
        ] + [
            f"CREATE TRIGGER trg_{table}_no_replace BEFORE INSERT ON {table} "
            f"WHEN EXISTS (SELECT 1 FROM {table} WHERE {_sqlite_meets_a_row(table)}) "
            "BEGIN SELECT RAISE(ABORT, 'scorecard rows are append-only'); END;"
        ]
    return []


for _model in SCORECARD_MODELS:
    for _dialect in ("postgresql", "sqlite"):
        for _statement in scorecard_triggers(_model.__tablename__, _dialect):
            event.listen(
                _model.__table__, "after_create", DDL(_statement).execute_if(dialect=_dialect)
            )


# ---------------------------------------------------------- folded text keys
@event.listens_for(User, "before_insert")
@event.listens_for(User, "before_update")
def _set_user_search_key(_mapper: Any, _connection: Any, target: User) -> None:
    target.search_key = user_search_key(target.email, target.display_name)


@event.listens_for(Bet, "before_insert")
@event.listens_for(Bet, "before_update")
def _set_bet_sportsbook_key(_mapper: Any, _connection: Any, target: Bet) -> None:
    target.sportsbook_key = fold(target.sportsbook)


# ------------------------------------------------------------- records pack (F05)
class RecordsStatement(Base):
    """One imported sportsbook statement or tracker CSV (F05). The raw file is never
    kept: only the values below and its rows. ``books`` is the file's sportsbooks as
    ``[[name, key], ...]`` (at most 25; ``key`` is ``textnorm.fold(name)``), stored once
    here instead of on every row. Written only by ``records/statements.py``; removed by
    the user, or with the account through the foreign key."""

    __tablename__ = "records_statements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: sportsbook_statement | tracker_csv: a label only, both follow the same rules.
    kind: Mapped[str] = mapped_column(String(24))
    label: Mapped[str] = mapped_column(String(80))
    #: The one sportsbook of the file, or null when its rows carry a sportsbook column.
    sportsbook: Mapped[str | None] = mapped_column(String(80))
    books: Mapped[list[list[str]]] = mapped_column(JSON)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    row_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class RecordsStatementRow(Base):
    """One wager line of an imported statement, its values as written in the file:
    either ``profit``, or ``stake`` and ``payout``. ``book`` indexes the statement's
    ``books``."""

    __tablename__ = "records_statement_rows"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    statement_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("records_statements.id", ondelete="CASCADE"), index=True
    )
    book: Mapped[int] = mapped_column(Integer)
    settled_on: Mapped[date] = mapped_column(Date)
    profit: Mapped[Decimal | None] = mapped_column(MONEY)
    stake: Mapped[Decimal | None] = mapped_column(MONEY)
    payout: Mapped[Decimal | None] = mapped_column(MONEY)


# ------------------------------------------------------------------- bet tags (F15)
class BetTag(Base):
    """Bet tags (F15): one of the user's private labels for their bets.

    ``name`` is the text as typed (stripped); ``name_key`` is ``textnorm.fold(name)``,
    written by ``bettags/names.clean_name`` (the one place names are made), and unique per
    account, so "Hunch" and "hunch" are one tag. No ``User`` relationship: the database
    cascades (SQLite runs with ``PRAGMA foreign_keys=ON``).
    """

    __tablename__ = "bet_tags"
    __table_args__ = (Index("uq_bet_tags_user_name_key", "user_id", "name_key", unique=True),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(40))
    name_key: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class BetTagLink(Base):
    """Bet tags (F15): one tag on one bet. Written only by ``bettags.service.add_links``
    (an AST test checks no other module inserts one)."""

    __tablename__ = "bet_tag_links"

    bet_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("bets.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("bet_tags.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: hand | rule | import
    via: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class BetTagRule(Base):
    """Bet tags (F15): a bulk rule. ``conditions`` is the canonical dict of
    ``bettags.rules.Conditions`` (text as typed; compared folded)."""

    __tablename__ = "bet_tag_rules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    tag_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("bet_tags.id", ondelete="CASCADE"), index=True
    )
    conditions: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
