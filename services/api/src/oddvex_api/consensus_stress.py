"""The request switch of the consensus stress test (F09, flag ``consensus_stress``).

``GET /v1/value?stress=true`` adds a ``stress`` member to each value row: every book in the
row's comparison, each quote's age, and the comparison recomputed with each book removed in
turn (``value.consensus_stress``, built in ``Board._value_row``). Without the parameter
nothing here reads anything: no flag, no account, today's request. With it the parameter
is ignored, and today's answer given, while the flag is off or when the caller is not
entitled to the feature. The caller's identity for the entitlement is read strictly
(:func:`deps.optional_account`): a token that fails any check is a visitor, never a 401.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query

from .deps import BearerDep, DbDep, NowDep, SettingsDep, optional_account
from .entitlements.service import entitlements_of
from .flags import service as flags

#: The flag and the entitlement catalog key: the same name.
FLAG = FEATURE = "consensus_stress"

STRESS_DESCRIPTION = (
    "`true` adds a `stress` member to each row: every book in its comparison, each quote's "
    "age, and the comparison recomputed with each book removed in turn. Behind the "
    "`consensus_stress` flag; while the flag is off, or when the caller is not entitled, the "
    "parameter is ignored."
)


def get_stress(
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    credentials: BearerDep,
    stress: Annotated[bool, Query(description=STRESS_DESCRIPTION)] = False,
) -> bool:
    """Whether this request's value rows carry their stress test."""
    if not stress:
        return False
    if not flags.is_enabled(db, FLAG, settings):
        return False
    account = optional_account(db, settings, credentials)
    return entitlements_of(db, account, now, settings).check(FEATURE).enabled


StressDep = Annotated[bool, Depends(get_stress)]
