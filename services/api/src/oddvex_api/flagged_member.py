"""One gate for an optional member of a public answer that is behind a flag and a tier.

A dependency built by :func:`flagged_member` is True only when the request sends
``{param}=true``, the flag is on and the caller's entitlements allow the feature; otherwise
False, and the parameter is ignored. Without the parameter nothing is read: the request is
the one before the member existed. Once the parameter is sent and the flag is on, the caller
is read by the strict, non-raising :func:`~oddvex_api.deps.optional_account` (a token that
fails any check is a visitor, never a 401), and the tier is decided only by P0.3's catalog through
:func:`~oddvex_api.entitlements.service.entitlements_of`. Not in ``deps.py``, because
``flags.service`` imports ``deps``.
"""

# No ``from __future__ import annotations``: the dependency's parameter annotation names
# the closure's ``param`` and ``description``, which FastAPI must see evaluated.
from collections.abc import Callable
from typing import Annotated

from fastapi import Query

from .deps import BearerDep, DbDep, NowDep, SettingsDep, optional_account
from .entitlements.service import entitlements_of
from .flags import service as flags
from .flags.catalog import KNOWN_FLAGS


def flagged_member(flag: str, feature: str, param: str, description: str) -> Callable[..., bool]:
    """A dependency: True only when the request sends ``{param}=true``, the flag is on and
    the caller's entitlements allow ``feature``. Otherwise False: the parameter is ignored."""
    if flag not in KNOWN_FLAGS:
        raise KeyError(f"unknown feature flag {flag!r}")

    def dependency(
        db: DbDep,
        settings: SettingsDep,
        now: NowDep,
        credentials: BearerDep,
        on: Annotated[bool, Query(alias=param, description=description)] = False,
    ) -> bool:
        if not on:
            return False  # no parameter: today's request, nothing read
        if not flags.is_enabled(db, flag, settings):
            return False  # ignored while the flag is off
        # The account is read only now, so a signed-in request without the parameter, or
        # with the flag off, runs no query it did not run before.
        account = optional_account(db, settings, credentials)
        return entitlements_of(db, account, now, settings).check(feature).enabled

    dependency.__name__ = f"flagged_member_{param}"
    return dependency
