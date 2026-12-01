"""The suppression hook: ``check(db, user_id, now)``.

Every opportunity surface and every notification channel calls it first (P0.6, hard
rule 4). It answers "suppressed" exactly when the ``suppression_hook`` flag is on and
P0.4's :func:`~oddvex_api.profile.reader.suppression_state` says the user is quiet at
``now`` (the user's own Quiet Mode, or a quiet that Plan Mode started; Plan Mode alone
does not suppress, P0.4's contract).

It never reads a clock, never caches and commits nothing. It never consults plans or
entitlements: a safety feature is always free, so every user can be suppressed. A
database error propagates: a sender or a surface fails rather than showing something to
a user who may be quiet.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..flags import service as flags
from ..profile.reader import suppression_state
from .verdict import NOT_SUPPRESSED, Verdict

FLAG = "suppression_hook"


def check(db: Session, user_id: str | None, now: datetime) -> Verdict:
    """Whether ``user_id`` is suppressed at ``now``.

    ``now`` must be timezone-aware (``ValueError`` otherwise, whatever the flag).
    ``user_id`` None is an anonymous viewer: never suppressed, and no query is made.
    Flag off: not suppressed, after one ``SELECT`` on ``feature_flags`` and before any
    profile is read. Flag on: one primary-key ``SELECT`` on ``profile_settings``.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if user_id is None:
        return NOT_SUPPRESSED
    if not flags.is_enabled(db, FLAG):
        return NOT_SUPPRESSED
    state = suppression_state(db, user_id, now)
    if not state.suppressed:
        return NOT_SUPPRESSED
    return Verdict(True, state.quiet_source)
