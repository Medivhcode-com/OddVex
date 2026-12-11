"""The request switch of the consensus stress test (F09, flag ``consensus_stress``).

``GET /v1/value?stress=true`` adds a ``stress`` member to each value row: every book in the
row's comparison, each quote's age, and the comparison recomputed with each book removed in
turn (``value.consensus_stress``, built in ``Board._value_row``). Without the parameter
nothing here reads anything: no flag, no account, today's request. With it the parameter
is ignored, and today's answer given, while the flag is off or when the caller is not
entitled to the feature. The caller's identity for the entitlement is read strictly
(:func:`deps.optional_account`): a token that fails any check is a visitor, never a 401.
The switch is built by :func:`~oddvex_api.flagged_member.flagged_member`, the one gate for
optional, flagged members (F10).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from .flagged_member import flagged_member

#: The flag and the entitlement catalog key: the same name.
FLAG = FEATURE = "consensus_stress"
#: The query parameter.
PARAM = "stress"

STRESS_DESCRIPTION = (
    "`true` adds a `stress` member to each row: every book in its comparison, each quote's "
    "age, and the comparison recomputed with each book removed in turn. Behind the "
    "`consensus_stress` flag; while the flag is off, or when the caller is not entitled, the "
    "parameter is ignored."
)

#: Whether this request's value rows carry their stress test: built by the one gate for
#: flagged members (F10's ``flagged_member``).
StressDep = Annotated[bool, Depends(flagged_member(FLAG, FEATURE, PARAM, STRESS_DESCRIPTION))]
