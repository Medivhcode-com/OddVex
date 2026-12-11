"""Feature flag state: in-code defaults overridden by rows in ``feature_flags``."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..db import FeatureFlag, utcnow
from ..deps import DbDep, SettingsDep
from ..errors import ApiError
from .catalog import KNOWN_FLAGS


def default_of(key: str, settings: Settings | None = None) -> bool:
    """The in-code default of a flag for the running environment.

    ``settings`` is the app's settings; without it the process environment is read, and
    only for the flags whose default depends on ``ODDVEX_ENV``.
    """
    spec = KNOWN_FLAGS[key]
    if spec.default_in_production is None:
        return spec.default
    return spec.default_for((settings or get_settings()).is_production)


def settings_problem(key: str, settings: Settings | None = None) -> str | None:
    """Why the settings a flag's feature needs cannot work together, or ``None``
    (``FlagSpec.settings_problem``). While there is one the flag reads as off."""
    spec = KNOWN_FLAGS.get(key)
    if spec is None or spec.settings_problem is None:
        return None
    return spec.settings_problem(settings or get_settings())


def flag_states(db: Session, settings: Settings | None = None) -> dict[str, bool]:
    """Every known flag and whether it is on, in catalog order."""
    stored = {
        row.key: row.enabled
        for row in db.scalars(select(FeatureFlag).where(FeatureFlag.key.in_(KNOWN_FLAGS)))
    }
    own = {
        key: stored.get(key, default_of(key, settings)) and settings_problem(key, settings) is None
        for key in KNOWN_FLAGS
    }
    return {key: _with_required(key, own) for key in KNOWN_FLAGS}


def _with_required(key: str, own: dict[str, bool]) -> bool:
    """``own[key]``, and off while a flag it ``requires`` (transitively) is off."""
    return own[key] and all(_with_required(r, own) for r in KNOWN_FLAGS[key].requires)


def _required_closure(keys: tuple[str, ...]) -> list[str]:
    """``keys`` and every flag they ``require``, transitively, each once."""
    seen: list[str] = []
    pending = list(keys)
    while pending:
        key = pending.pop()
        if key not in seen:
            seen.append(key)
            pending.extend(KNOWN_FLAGS[key].requires)
    return seen


def flags_on(
    db: Session, keys: tuple[str, ...], settings: Settings | None = None
) -> dict[str, bool]:
    """Whether each of ``keys`` is on, exactly as :func:`is_enabled` answers it, read with
    one query for the keys and every flag they ``require`` (F07: P0.2's provenance
    parameter reads its own flag and ``tap_to_explain`` in the one statement it ran)."""
    wanted = _required_closure(keys)
    rows = db.execute(
        select(FeatureFlag.key, FeatureFlag.enabled).where(FeatureFlag.key.in_(wanted))
    )
    stored = dict(rows.tuples().all())
    own = {
        key: bool(stored.get(key, default_of(key, settings)))
        and settings_problem(key, settings) is None
        for key in wanted
    }
    return {key: _with_required(key, own) for key in keys}


def is_enabled(db: Session, key: str, settings: Settings | None = None) -> bool:
    """Whether a flag is on: the stored override if there is one, else the default; off,
    whatever either says, while the settings its feature needs cannot work together or a
    flag it ``requires`` is off. A flag without ``requires`` runs one query, as before."""
    if settings_problem(key, settings) is not None:
        return False
    stored = db.scalar(select(FeatureFlag.enabled).where(FeatureFlag.key == key))
    own = default_of(key, settings) if stored is None else bool(stored)
    if not own:
        return False
    return all(is_enabled(db, required, settings) for required in KNOWN_FLAGS[key].requires)


def reads_off_because(key: str, own: bool, states: dict[str, bool]) -> str | None:
    """Why a flag whose own state is ``own`` reads as off although that state is on: the
    first flag it ``requires`` that reads as off (``states`` is :func:`flag_states`)."""
    if not own:
        return None
    for required in KNOWN_FLAGS[key].requires:
        if not states[required]:
            return f"Reads as off: needs {required}"
    return None


def set_flag(
    db: Session, key: str, enabled: bool, settings: Settings | None = None
) -> tuple[bool, FeatureFlag]:
    """Store an override. Returns ``(previous effective state, row)``. Not committed."""
    spec = KNOWN_FLAGS[key]
    row = db.get(FeatureFlag, key)
    previous = default_of(key, settings) if row is None else row.enabled
    if row is None:
        row = FeatureFlag(key=key, description=spec.description, enabled=enabled)
        db.add(row)
    else:
        row.enabled = enabled
        row.description = spec.description
        row.updated_at = utcnow()
    return previous, row


def feature_disabled(key: str) -> ApiError:
    return ApiError(404, "feature_disabled", "This feature is not available", details={"flag": key})


def require_flag(key: str) -> Callable[[Session, Settings], None]:
    """FastAPI dependency: 404 ``feature_disabled`` while the flag is off."""
    if key not in KNOWN_FLAGS:
        raise KeyError(f"unknown feature flag {key!r}")

    def dependency(db: DbDep, settings: SettingsDep) -> None:
        if not is_enabled(db, key, settings):
            raise feature_disabled(key)

    return dependency
