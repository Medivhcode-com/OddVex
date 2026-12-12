"""The one writer of ``profile_settings``, and the shapes the routes answer with.

Every write goes through :func:`_write`:

1. the account's row in ``users`` is locked (``FOR NO KEY UPDATE`` on PostgreSQL), so
   the writes of one user wait for each other, a first write included, and an account
   that is being deleted is noticed here and not as a failed insert;
2. the stored row is read from the database, never from what the session loaded
   earlier, and compared with what is wanted: a write that changes nothing writes
   nothing, keeps ``version`` and creates no row;
3. the row is created if there is none (``ON CONFLICT DO NOTHING``, so two first writes
   cannot fail each other where there is no row lock), and one ``UPDATE`` sets the
   changed columns and ``version = version + 1``. The increment is computed in SQL, so
   two writers can never store the same version.

Nothing here commits: the caller commits.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi.exceptions import RequestValidationError
from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import ProfileSettings, User
from ..errors import ApiError
from ..providers import SportsDataProvider
from ..quant import money
from ..schemas import SportsbookRef
from .catalog import (
    CLEAR_MODE,
    CLEAR_MODE_FEATURE,
    DEFAULT_DISPLAY_MODE,
    MAX_BOOKS_HELD,
    MAX_UNIT_SIZE,
    ODDS_FORMATS,
    PLAN_MODES,
    QUIET_SOURCES,
    UNKNOWN_STATE,
    US_STATES,
    PlanMode,
    QuietSource,
)
from .display import ClearAnswer
from .reader import SuppressionState, _aware, held_books, state_of, stored_row
from .schemas import (
    ProfileSettingsExportOut,
    ProfileSettingsOptionsOut,
    ProfileSettingsOut,
    ProfileSettingsUpdate,
    QuietOut,
    StateOptionOut,
)

#: Smallest unit size the money column holds above zero.
MIN_UNIT_SIZE = Decimal("0.01")

#: What a user with no row has: the column defaults. A write that would only repeat
#: these creates no row. ``odds_format`` is ``None``, "not chosen": the row a state, a
#: book or a quiet creates must not stand for a format nobody chose, because a client
#: shows its own device's format until the account holds a choice.
DEFAULTS: dict[str, Any] = {
    "state": UNKNOWN_STATE,
    "books_held": [],
    "odds_format": None,
    "unit_size": None,
    "display_mode": DEFAULT_DISPLAY_MODE,
    "quiet_user_on": False,
    "quiet_user_since": None,
    "quiet_user_until": None,
    "quiet_plan_on": False,
    "quiet_plan_since": None,
    "quiet_plan_until": None,
    "plan_mode": "off",
    "dollar_view": False,
}

Stored = Mapping[str, Any]


class ProfileOwnerMissing(LookupError):
    """The account a profile write is for does not exist (any more)."""


def _stored(row: ProfileSettings | None) -> dict[str, Any]:
    if row is None:
        return dict(DEFAULTS)
    return {name: getattr(row, name) for name in DEFAULTS}


def _insert_defaults(session: Session, user_id: str, now: datetime) -> None:
    dialect = session.get_bind().dialect.name
    values = {**DEFAULTS, "user_id": user_id, "version": 0, "created_at": now, "updated_at": now}
    if dialect == "postgresql":
        statement: Any = postgresql.insert(ProfileSettings).values(**values)
    elif dialect == "sqlite":
        statement = sqlite.insert(ProfileSettings).values(**values)
    else:  # pragma: no cover - the API runs on these two
        raise RuntimeError(f"profile settings are not supported on {dialect}")
    try:
        session.execute(statement.on_conflict_do_nothing(index_elements=["user_id"]))
    except IntegrityError as exc:
        # Not the primary key (that is ignored above): the account was deleted between
        # the lock and here, which only a database without row locks allows.
        raise ProfileOwnerMissing(user_id) from exc


def _write(
    session: Session,
    user_id: str,
    now: datetime,
    wanted: Callable[[Stored], Mapping[str, Any]],
) -> tuple[ProfileSettings | None, list[str]]:
    """Apply ``wanted(stored columns)`` and return the row and the names of the columns
    that changed (none: nothing was written; the row is ``None`` if there is none)."""
    _aware(now)
    owner = session.scalar(
        select(User.id).where(User.id == user_id).with_for_update(key_share=True)
    )
    if owner is None:
        raise ProfileOwnerMissing(user_id)
    row = stored_row(session, user_id)
    current = _stored(row)
    changed = {name: value for name, value in wanted(current).items() if current[name] != value}
    if not changed:
        return row, []
    if row is None:
        _insert_defaults(session, user_id, now)
    session.execute(
        update(ProfileSettings)
        .where(ProfileSettings.user_id == user_id)
        .values(**changed, version=ProfileSettings.version + 1, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    return stored_row(session, user_id), sorted(changed)


# ------------------------------------------------------------------ the user's own
def _books(provider: SportsDataProvider, keys: list[str]) -> list[str]:
    """The keys to store: de-duplicated, in the provider's order. 422 for a key the
    provider does not have (the code the placement join uses)."""
    known = [book.key for book in provider.list_sportsbooks()]
    wanted = set(keys)
    unknown = sorted(wanted.difference(known))
    if unknown:
        raise ApiError(
            422,
            "unknown_sportsbook",
            "Unknown sportsbook key",
            details={"unknown": unknown[:MAX_BOOKS_HELD]},
        )
    return [key for key in known if key in wanted]


def _unit_size(value: float | None) -> Decimal | None:
    """Cents, rounded half up as a stake is. 422 for an amount stored as 0.00."""
    if value is None:
        return None
    stored = money(Decimal(str(value)))
    if stored < MIN_UNIT_SIZE or stored > MAX_UNIT_SIZE:
        raise ApiError(
            422,
            "invalid_unit_size",
            f"The unit size must be between {MIN_UNIT_SIZE} and {MAX_UNIT_SIZE}",
            details={"min_unit_size": str(MIN_UNIT_SIZE), "max_unit_size": MAX_UNIT_SIZE},
        )
    return stored


#: What ``main`` answered before F08 for ``display_mode: "clear"``: the schema's literal
#: error. While Clear Mode is off the refusal is these same bytes.
_CLEAR_OFF_ERROR: dict[str, Any] = {
    "type": "literal_error",
    "loc": ("body", "display_mode"),
    "msg": "Input should be 'standard'",
    "input": CLEAR_MODE,
}


def _check_clear(clear_answer: Callable[[], ClearAnswer]) -> None:
    """A body that sends ``display_mode: "clear"`` is refused unless Clear Mode is
    allowed: while the flag is off with the 422 that the schema gave before F08, and
    for a plan that does not include it with P0.3's ``403 plan_required``."""
    answer, ent = clear_answer()
    if answer == "flag_off":
        raise RequestValidationError([_CLEAR_OFF_ERROR])
    if answer == "not_entitled":
        assert ent is not None
        ent.require(CLEAR_MODE_FEATURE)


def update_profile(
    session: Session,
    provider: SportsDataProvider,
    user_id: str,
    body: ProfileSettingsUpdate,
    now: datetime,
    *,
    clear_answer: Callable[[], ClearAnswer],
) -> tuple[ProfileSettings | None, list[str]]:
    """Store the fields ``body`` carried. Returns the row (``None`` when the user still
    has none) and the names of the fields that changed. ``books_held`` replaces the
    stored list as a whole, keys the provider no longer has included.

    ``clear_answer`` (``display.clear_mode_once``) is called only when the body sends
    ``display_mode: "clear"``, before anything else is checked or locked."""
    sent = body.sent()
    if sent.get("display_mode") == CLEAR_MODE:
        _check_clear(clear_answer)
    wanted: dict[str, Any] = {}
    for name, value in sent.items():
        if name == "books_held":
            wanted[name] = _books(provider, value)
        elif name == "unit_size":
            wanted[name] = _unit_size(value)
        else:
            wanted[name] = value
    return _write(session, user_id, now, lambda _: wanted)


def update_profile_adding_books(
    session: Session,
    provider: SportsDataProvider,
    user_id: str,
    body: ProfileSettingsUpdate | None,
    books_add: list[str],
    now: datetime,
) -> tuple[ProfileSettings | None, list[str]]:
    """Store the fields ``body`` carried, as :func:`update_profile` does, and add the
    sportsbooks ``books_add`` to the books held, in the same write (F14's confirm).

    Added, never replaced: every stored key stays stored, a key the provider no longer has
    included (:func:`~.reader.held_books` hides such a key; ``books_held`` sent to
    :func:`update_profile` drops it). The list becomes the provider's keys in its order,
    then the stored keys it no longer has, in their stored order; when every key of
    ``books_add`` is already stored it is not touched. 422 ``unknown_sportsbook`` for a key
    of ``books_add`` the provider does not have. How many books may be held is the
    caller's check. ``body`` must not carry ``books_held``."""
    sent = body.sent() if body is not None else {}
    if "books_held" in sent:
        raise ValueError("books_held is replaced with update_profile, not added to")
    adding = _books(provider, books_add)
    known = [book.key for book in provider.list_sportsbooks()]
    fields: dict[str, Any] = {
        name: _unit_size(value) if name == "unit_size" else value for name, value in sent.items()
    }

    def wanted(current: Stored) -> dict[str, Any]:
        stored = list(current["books_held"] or ())
        if set(adding) <= set(stored):
            return fields
        keep = set(stored) | set(adding)
        listed = [key for key in known if key in keep]
        return {**fields, "books_held": listed + [key for key in stored if key not in known]}

    return _write(session, user_id, now, wanted)


# -------------------------------------------------- quiet and plan state (F11, F23)
def set_quiet(
    session: Session,
    user_id: str,
    *,
    on: bool,
    source: QuietSource,
    now: datetime,
    until: datetime | None = None,
) -> SuppressionState:
    """Start, change or end the quiet of one ``source``; the other source's quiet is
    never touched, so a plan's quiet cannot end the user's own break and the user ending
    their break cannot end a plan's quiet. Returns the state at ``now``.

    ``on=True`` sets that source's quiet with the end ``until`` (None: until it is
    ended; otherwise later than ``now``). Its start stays as it is while the quiet is
    still in effect and becomes ``now`` otherwise. ``on=False`` ends it. Who may change
    or end a quiet, and when, is the caller's rule (F11 for ``user``, F23 for ``plan``).
    Raises ``ValueError`` for a bad argument and :class:`ProfileOwnerMissing` when the
    account does not exist. Not committed.
    """
    _aware(now)
    if source not in QUIET_SOURCES:
        raise ValueError(f"unknown quiet source {source!r}")
    if until is not None:
        if not on:
            raise ValueError("until is only for on=True")
        if _aware(until) <= now:
            raise ValueError("until must be later than now")
    on_key, since_key, until_key = (f"quiet_{source}_{part}" for part in ("on", "since", "until"))

    def wanted(current: Stored) -> dict[str, Any]:
        if not on:
            return {on_key: False, since_key: None, until_key: None}
        ends = current[until_key]
        running = current[on_key] and (ends is None or now < ends)
        since = current[since_key] if running and current[since_key] is not None else now
        return {on_key: True, since_key: since, until_key: until}

    row, _ = _write(session, user_id, now, wanted)
    return state_of(row, now)


def set_plan_mode(
    session: Session, user_id: str, *, mode: PlanMode, now: datetime
) -> SuppressionState:
    """Record that Plan Mode is on or off for the user. It silences nothing by itself:
    F23 starts a quiet with ``set_quiet(source="plan")`` when its rules say so. Raises
    as :func:`set_quiet` does. Not committed."""
    if mode not in PLAN_MODES:
        raise ValueError(f"unknown plan mode {mode!r}")
    row, _ = _write(session, user_id, now, lambda _: {"plan_mode": mode})
    return state_of(row, now)


# ------------------------------------------------------------------------- shapes
def _display_mode(stored: str, clear_allowed: Callable[[], bool]) -> str:
    """``clear`` only while Clear Mode is allowed (asked only for a stored ``clear``);
    ``standard`` for anything else, a value this build does not know included."""
    if stored == CLEAR_MODE:
        return CLEAR_MODE if clear_allowed() else DEFAULT_DISPLAY_MODE
    return DEFAULT_DISPLAY_MODE


def profile_out(
    row: ProfileSettings | None,
    provider: SportsDataProvider,
    now: datetime,
    *,
    clear_allowed: Callable[[], bool],
    dollar_view_flag: bool = False,
) -> ProfileSettingsOut:
    """The document both routes answer with; ``None`` is a user who has set nothing.
    ``dollar_view`` is in it only while the ``dollar_view`` flag is on (F06).
    ``clear_allowed`` is called only when the stored display mode is ``clear`` (F08)."""
    stored = _stored(row)
    state = state_of(row, now)
    return ProfileSettingsOut(
        version=row.version if row is not None else 0,
        updated_at=row.updated_at if row is not None else None,
        # A stored value this build does not know reads as the default.
        state=stored["state"] if stored["state"] in US_STATES else UNKNOWN_STATE,
        books_held=held_books(row, provider),
        # Null: not chosen. A stored value this build does not know reads as not chosen
        # too, so each client keeps showing its own device's format.
        odds_format=stored["odds_format"] if stored["odds_format"] in ODDS_FORMATS else None,
        unit_size=float(stored["unit_size"]) if stored["unit_size"] is not None else None,
        display_mode=_display_mode(stored["display_mode"], clear_allowed),  # type: ignore[arg-type]
        quiet=QuietOut(
            on=state.quiet,
            source=state.quiet_source,
            since=state.quiet_since,
            until=state.quiet_until,
        ),
        plan_mode=state.plan_mode,
        dollar_view=bool(stored["dollar_view"]) if dollar_view_flag else None,
    )


def options_out(
    provider: SportsDataProvider, *, display_modes: list[str]
) -> ProfileSettingsOptionsOut:
    """``display_modes`` is ``display.offered_display_modes(...)``."""
    return ProfileSettingsOptionsOut(
        states=[StateOptionOut(code=code, name=name) for code, name in US_STATES.items()],
        unknown_state=UNKNOWN_STATE,
        books=[SportsbookRef(key=b.key, name=b.name) for b in provider.list_sportsbooks()],
        odds_formats=list(ODDS_FORMATS),
        display_modes=display_modes,
        max_books_held=MAX_BOOKS_HELD,
        max_unit_size=MAX_UNIT_SIZE,
        data_mode=provider.data_mode,  # type: ignore[arg-type]
    )


def export_out(session: Session, user_id: str) -> ProfileSettingsExportOut | None:
    """The stored row for the account export, whatever the flag says; ``None`` when the
    user has none."""
    row = stored_row(session, user_id)
    if row is None:
        return None
    return ProfileSettingsExportOut(
        **{
            name: getattr(row, name)
            for name in ProfileSettingsExportOut.model_fields
            if name not in ("unit_size", "dollar_view")
        },
        unit_size=float(row.unit_size) if row.unit_size is not None else None,
        # Only a stored ``true`` is exported: it can only have been set while the flag was
        # on, so an account that never used the setting exports exactly as before F06.
        dollar_view=True if row.dollar_view else None,
    )
