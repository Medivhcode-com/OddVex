"""Counting uses of a capped allowance (F01: Check My Bet's free daily checks).

P0.3 decides *whether* a caller may use a feature and how many uses the plan includes
(``Access.limit``); this module counts them, one row per account and feature in
``entitlement_uses``. A row is written only for a caller with a numeric limit of at least
1, so nothing is written for an unlimited caller or while ``premium_gating`` is off.

:func:`take` takes one use in at most three statements, each its own function so that a
test can interleave two sessions:

1. a conditional ``UPDATE`` that adds one only while ``used < limit`` in the same window
   (or restarts the count in a new window);
2. if no row changed, an ``INSERT ... ON CONFLICT DO NOTHING RETURNING`` of ``used = 1``;
3. if that inserted nothing (another request inserted first), the update again.

On PostgreSQL (read committed) the conditional update re-checks its ``WHERE`` after
waiting for the other transaction's write, and SQLite has one writer, so two requests
never both take the last use. Statements are SQLAlchemy Core against the mapped table,
so ``window_start`` binds through ``UTCDateTime`` on both databases.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy import Table, and_, case, or_, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from ..db import EntitlementUse

_TABLE = cast(Table, EntitlementUse.__table__)


def day_window(now: datetime) -> datetime:
    """00:00 UTC of ``now``'s day: the window F01's daily cap counts in."""
    moment = now.astimezone(UTC)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def resets_at(window_start: datetime) -> datetime:
    return window_start + timedelta(days=1)


def used_in(session: Session, user_id: str, feature: str, window_start: datetime) -> int:
    """Uses counted in this window: one primary-key read, 0 without a row or for a row
    from an earlier window."""
    row = session.get(EntitlementUse, (user_id, feature))
    if row is None or row.window_start != window_start:
        return 0
    return row.used


def exhausted(
    session: Session, user_id: str, feature: str, limit: int, window_start: datetime
) -> bool:
    """Whether no use is left in this window (the route's pre-check, before any work)."""
    return limit < 1 or used_in(session, user_id, feature, window_start) >= limit


def conditional_update(
    session: Session, user_id: str, feature: str, limit: int, window_start: datetime
) -> bool:
    statement = (
        update(_TABLE)
        .where(
            and_(
                _TABLE.c.user_id == user_id,
                _TABLE.c.feature == feature,
                or_(_TABLE.c.window_start != window_start, _TABLE.c.used < limit),
            )
        )
        .values(
            used=case((_TABLE.c.window_start == window_start, _TABLE.c.used + 1), else_=1),
            window_start=window_start,
        )
    )
    return session.execute(statement).rowcount == 1  # type: ignore[attr-defined]


def insert_first(session: Session, user_id: str, feature: str, window_start: datetime) -> bool:
    """Insert the first use; false when the row already exists. Whether a row was inserted
    is read from ``RETURNING``: psycopg reports ``rowcount`` -1 for ``INSERT ... ON CONFLICT
    DO NOTHING`` (seen on the PostgreSQL test run), so the row count cannot say."""
    dialect = session.get_bind().dialect.name
    insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
    statement = (
        insert(_TABLE)
        .values(user_id=user_id, feature=feature, window_start=window_start, used=1)
        .on_conflict_do_nothing(index_elements=[_TABLE.c.user_id, _TABLE.c.feature])
        .returning(_TABLE.c.used)
    )
    return session.execute(statement).first() is not None


def take(session: Session, user_id: str, feature: str, limit: int, window_start: datetime) -> bool:
    """Take one use of ``feature`` in the window; false when none is left. The caller
    commits. Writes nothing for a limit below 1."""
    if limit < 1:
        return False
    if conditional_update(session, user_id, feature, limit, window_start):
        return True
    if insert_first(session, user_id, feature, window_start):
        return True
    return conditional_update(session, user_id, feature, limit, window_start)
