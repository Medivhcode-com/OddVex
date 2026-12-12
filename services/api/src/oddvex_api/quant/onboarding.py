"""Import-First Setup (F14): the unit size proposed from a user's recent stakes.

Pure: no clock, no I/O, standard library only. The bounds are constants of version 1 of
``onboarding.unit_size``, defined here and not imported from the profile catalog, so a
later change there cannot silently change a pinned method (a test checks they agree today).
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .ev import money

#: Smallest and largest unit size proposed, in US dollars (P0.4 stores the same bounds).
FLOOR = Decimal("0.01")
CEILING = Decimal("1000000")
#: The fewest stakes a unit size is proposed from: one slip proposes its own stake.
MIN_SAMPLE = 1

UNIT_SIZE_OUTPUTS = ("unit_size", "sample_size", "reason")

_TWO = Decimal(2)


def unit_size(stakes: Sequence[str]) -> dict[str, Any]:
    """The median of ``stakes`` (decimal strings): the middle value, or the mean of the two
    middle values when the count is even, exactly, then rounded to the cent half up.

    ``reason`` is ``no_stakes`` when fewer than :data:`MIN_SAMPLE` stakes are given and
    ``out_of_range`` when the rounded median is below :data:`FLOOR` or above
    :data:`CEILING`; ``unit_size`` is then null. A median more than a dollar above the
    ceiling is out of range before it is rounded, so a stake of any length (a pasted slip's
    can have more digits than a cent can be rounded at) is out of range, never an error.
    """
    values = sorted(Decimal(text) for text in stakes)
    n = len(values)
    if n < MIN_SAMPLE:
        return {"unit_size": None, "sample_size": n, "reason": "no_stakes"}
    middle = n // 2
    median = values[middle] if n % 2 else (values[middle - 1] + values[middle]) / _TWO
    if median > CEILING + 1:
        return {"unit_size": None, "sample_size": n, "reason": "out_of_range"}
    rounded = money(median)
    if rounded < FLOOR or rounded > CEILING:
        return {"unit_size": None, "sample_size": n, "reason": "out_of_range"}
    return {"unit_size": float(rounded), "sample_size": n, "reason": None}
