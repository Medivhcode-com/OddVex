"""ISO weeks of the Leak Report: Monday 00:00 UTC to the next Monday (F03)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta

from ..errors import ApiError

_WEEK = re.compile(r"^(\d{4})-W(\d{2})$")


def parse_week(text: str) -> date:
    """The Monday of an ISO 8601 week written ``2026-W11``; 422 ``invalid_week`` otherwise."""
    found = _WEEK.match(text)
    if found is not None:
        try:
            return date.fromisocalendar(int(found.group(1)), int(found.group(2)), 1)
        except ValueError:
            pass
    raise ApiError(422, "invalid_week", "week must look like 2026-W11")


def monday_of(moment: datetime) -> date:
    day = moment.astimezone(UTC).date()
    return day - timedelta(days=day.weekday())


def label(monday: date) -> str:
    iso = monday.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def bounds(monday: date) -> tuple[datetime, datetime]:
    """``(starts_at, ends_at)`` of the week in UTC; ``ends_at`` is excluded."""
    starts_at = datetime.combine(monday, time(), tzinfo=UTC)
    return starts_at, starts_at + timedelta(days=7)


def weeks_back(monday: date, now: datetime) -> int:
    """Whole weeks between the current week and the week of ``monday`` (0: this week)."""
    return (monday_of(now) - monday).days // 7


__all__ = ["bounds", "label", "monday_of", "parse_week", "weeks_back"]
