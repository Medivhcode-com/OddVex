"""What other server code reads from a user's profile.

Three readers, each one primary-key ``SELECT`` with no cache and nothing committed:

* :func:`suppression_state` for the suppression hook (P0.6, hard rule 4);
* :func:`user_state` for anything that depends on state law (hard rule 6);
* :func:`profile_books` for the sportsbooks the user holds.

The contract of the first, for P0.6: **suppress exactly when** ``quiet`` **is true**
(``suppressed`` is the same answer under the name the hook uses). ``plan_mode`` alone
never suppresses: Plan Mode silences by starting a quiet with source ``plan``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import ProfileSettings
from ..flags import service as flags
from ..providers import SportsDataProvider
from .catalog import FLAG, QUIET_SOURCES, US_STATES, PlanMode, QuietSource


@dataclass(frozen=True, slots=True)
class SuppressionState:
    #: Quiet Mode is in effect at ``now``: the user's own quiet, a plan's quiet, or both.
    quiet: bool
    #: Who started it: ``user`` when the user's own quiet is in effect (also when a
    #: plan's is too), else ``plan``. None when ``quiet`` is false.
    quiet_source: QuietSource | None
    #: The earliest start among the quiets in effect. None when ``quiet`` is false.
    quiet_since: datetime | None
    #: When quiet ends by itself: None when ``quiet`` is false, and None while a quiet
    #: in effect has no end (it lasts until it is ended); else the latest end.
    quiet_until: datetime | None
    #: Plan Mode (F23) is switched on for the user. It does not suppress by itself.
    plan_mode: PlanMode

    @property
    def suppressed(self) -> bool:
        """The one answer the suppression hook acts on: the same as ``quiet``."""
        return self.quiet


NOT_QUIET = SuppressionState(False, None, None, None, "off")


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now


def state_of(row: ProfileSettings | None, now: datetime) -> SuppressionState:
    """The suppression state a row holds at ``now`` (the one rule, shared by
    :func:`suppression_state` and the profile route). ``None`` is a user with no row.

    A slot is in effect while it is on and has no end or ``now`` is before its end. A
    slot that has ended reads as off; nothing rewrites the row when it ends.
    """
    _aware(now)
    if row is None:
        return NOT_QUIET
    plan_mode: PlanMode = "on" if row.plan_mode == "on" else "off"
    in_effect: list[tuple[QuietSource, datetime | None, datetime | None]] = []
    for source in QUIET_SOURCES:
        until: datetime | None = getattr(row, f"quiet_{source}_until")
        if getattr(row, f"quiet_{source}_on") and (until is None or now < until):
            in_effect.append((source, getattr(row, f"quiet_{source}_since"), until))
    if not in_effect:
        return SuppressionState(False, None, None, None, plan_mode)
    starts = [since for _, since, _ in in_effect if since is not None]
    ends = [until for _, _, until in in_effect]
    return SuppressionState(
        quiet=True,
        quiet_source=in_effect[0][0],
        quiet_since=min(starts) if starts else None,
        quiet_until=None if None in ends else max(e for e in ends if e is not None),
        plan_mode=plan_mode,
    )


def quiet_slots_in_effect(row: ProfileSettings | None, now: datetime) -> tuple[QuietSource, ...]:
    """The quiet slots in effect at ``now``, in ``QUIET_SOURCES`` order, under
    :func:`state_of`'s rule: on, and no end or ``now`` before the end. ``None`` is a user
    with no row. F11 reads it to say which break is running (the user's own, which the
    user can end, or a plan's, which the user cannot end there)."""
    _aware(now)
    if row is None:
        return ()
    in_effect: list[QuietSource] = []
    for source in QUIET_SOURCES:
        until: datetime | None = getattr(row, f"quiet_{source}_until")
        if getattr(row, f"quiet_{source}_on") and (until is None or now < until):
            in_effect.append(source)
    return tuple(in_effect)


def stored_row(session: Session, user_id: str) -> ProfileSettings | None:
    """The row as the database holds it now, not as this session loaded it earlier."""
    return session.scalars(
        select(ProfileSettings)
        .where(ProfileSettings.user_id == user_id)
        .execution_options(populate_existing=True)
    ).first()


def suppression_state(session: Session, user_id: str, now: datetime) -> SuppressionState:
    """Quiet and plan state of ``user_id`` at ``now``, for the suppression hook.

    ``now`` is timezone-aware (``board.now`` or ``NowDep``); a naive value raises
    ``ValueError``. The function never reads a clock. A user with no row, and an id
    that does not exist, are not quiet; it never raises for a missing user. A database
    error is raised, not swallowed: the caller cannot tell from it that the user is not
    quiet.

    It does **not** look at the ``profile_settings`` flag: a quiet that a user or a plan
    started is not lifted by switching a settings flag off. Whether suppression is
    applied at all is the hook's own flag and decision; this reports stored facts.
    """
    _aware(now)
    return state_of(stored_row(session, user_id), now)


def user_state(session: Session, user_id: str) -> str | None:
    """The state the user told OddVex, such as ``"NJ"``, or ``None``: hide.

    ``None`` when the stored value is ``unknown``, when the user has no row, when the
    stored value is not a known code, and while the ``profile_settings`` flag is off (a
    state the user can no longer see or change must not keep deciding what is shown).
    The state is self-declared; nothing checks it against the user's location.
    """
    if not flags.is_enabled(session, FLAG):
        return None
    row = stored_row(session, user_id)
    if row is None or row.state not in US_STATES:
        return None
    return row.state


def held_books(row: ProfileSettings | None, provider: SportsDataProvider) -> list[str]:
    """The stored keys the running data provider has, in the provider's order. A stored
    key the provider no longer has stays stored and is not returned."""
    stored = set(row.books_held or ()) if row is not None else set()
    return [book.key for book in provider.list_sportsbooks() if book.key in stored]


def profile_books(session: Session, provider: SportsDataProvider, user_id: str) -> list[str]:
    """The sportsbooks the user holds, as keys of ``provider``, in its order. Empty when
    none are set and while the ``profile_settings`` flag is off."""
    if not flags.is_enabled(session, FLAG):
        return []
    return held_books(stored_row(session, user_id), provider)


__all__ = [
    "NOT_QUIET",
    "SuppressionState",
    "profile_books",
    "quiet_slots_in_effect",
    "state_of",
    "stored_row",
    "suppression_state",
    "user_state",
]
