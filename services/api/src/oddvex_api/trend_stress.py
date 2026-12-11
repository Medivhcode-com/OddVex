"""The request switch of the trend stress test (F10): the ``trend_stress`` parameter of the
player props answer, behind the ``trend_stress`` flag and entitlement."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from .flagged_member import flagged_member

FLAG = FEATURE = PARAM = "trend_stress"

DESCRIPTION = (
    "`true` adds a `trend_stress` member: the recent hit rate beside every logged game in "
    "the same split, the games they share, and whether dropping one game or leaving out "
    "games past regulation changes the result materially. Behind the `trend_stress` flag; "
    "while it is off, or when the caller is not entitled, the parameter is ignored."
)

#: True when this request gets the member.
TrendStressDep = Annotated[bool, Depends(flagged_member(FLAG, FEATURE, PARAM, DESCRIPTION))]
