"""Exact texts for stored numbers and times (F02).

Exception keys, revert checks and sentences compare and show stored values through these,
so the answer does not depend on how a driver reads a ``Numeric`` column (SQLite reads it
through a float and can return ``47.7300000001``; PostgreSQL returns ``47.73``). Each is a
rounding of a stored value to its column's scale, half up, as the columns store it: no
arithmetic on the value.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

_CENT = Decimal("0.01")
_ODDS = Decimal("0.000001")


def money_text(value: Decimal | float | int | None) -> str:
    """A money column's value as text with two places (``"47.73"``), or ``""`` for null."""
    if value is None:
        return ""
    return str(Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP))


def odds_text(value: Decimal | float | None) -> str:
    """A price column's value as text with six places, or ``""`` for null."""
    if value is None:
        return ""
    return str(Decimal(str(value)).quantize(_ODDS, rounding=ROUND_HALF_UP))


def time_text(value: datetime | None) -> str | None:
    """A UTC time in ISO 8601 (``2026-01-10T05:00:00+00:00``), or None."""
    return value.astimezone(UTC).isoformat() if value is not None else None
