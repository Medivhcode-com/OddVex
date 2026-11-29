"""Organisations and their keys: who the ``b2b`` entitlement key belongs to.

An organisation is a name. An administrator creates it, issues keys for it and gives it
a ``b2b`` grant (``admin_router.py``). A key is sent as
``Authorization: Bearer ovk_<key id>_<secret>``, the header that already carries a user
token, so no new header has to be kept out of logs. The secret is 32 random bytes; only
its SHA-256 is stored, and it is shown once, when the key is issued.

A route for organisations asks the same kind of helper a user route asks::

    @router.get("/b2b/odds", dependencies=[Depends(require_b2b("b2b.odds_api"))])

    def route(org: OrganizationDep): org.check("b2b.odds_api").enabled

Order of the answers: ``404 feature_disabled`` while ``entitlement_keys`` is off, then
``429`` past the sign-in routes' number of requests per client address and minute
(counted separately from sign-ins), then ``401 invalid_api_key`` (the same
answer for a missing header, a malformed key, an unknown id, a wrong secret and a revoked
key), then ``403 b2b_entitlement_required``. The two kinds of caller never cross: a user
route answers an organisation key with ``401 invalid_token``, and these routes answer a
user token with ``401 invalid_api_key``.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from ..db import EntitlementGrant, Organization, OrganizationKey, new_id
from ..deps import DbDep, NowDep, SettingsDep
from ..errors import ApiError
from ..flags import service as flags
from ..ratelimit import client_ip, too_many_requests
from . import catalog
from .service import (
    KEYS_FLAG,
    Access,
    GrantFacts,
    feature_spec,
    live_grants,
    resolve_b2b,
    to_access,
)

KEY_PREFIX = "ovk_"
#: ``ovk_`` + the key's id (32 hex) + ``_`` + the secret (43 URL-safe characters).
_KEY_RE = re.compile(r"ovk_([0-9a-f]{32})_([A-Za-z0-9_-]{43})")
#: Longer text is not looked at.
MAX_KEY_LENGTH = 128
#: Compared against when the id names no key, so both paths do the same work.
_NO_HASH = "0" * 64

_organization_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="OrganizationKey",
    description="An organisation key, as issued by an administrator: ovk_<id>_<secret>",
)


def _limit_by_address(request: Request) -> None:
    """The sign-in routes' number per client address and minute
    (``rate_limit_auth_per_minute``), counted in a bucket of its own so that organisation
    calls never use up anyone's sign-in attempts, nor the reverse. No new setting."""
    settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    allowed, retry_after = request.app.state.rate_limiter.check(
        f"b2b:{client_ip(request)}", int(settings.rate_limit_auth_per_minute)
    )
    if not allowed:
        raise too_many_requests(retry_after)


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def new_key() -> tuple[str, str, str]:
    """``(key id, hash to store, the key text to show once)``."""
    key_id = new_id()
    secret = secrets.token_urlsafe(32)
    return key_id, hash_secret(secret), f"{KEY_PREFIX}{key_id}_{secret}"


def invalid_api_key() -> ApiError:
    return ApiError(
        401,
        "invalid_api_key",
        "The organisation key is missing or not valid",
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate(db: Session, text: str | None) -> Organization:
    """The organisation a key belongs to, or ``401 invalid_api_key``."""
    match = _KEY_RE.fullmatch(text) if text and len(text) <= MAX_KEY_LENGTH else None
    if match is None:
        raise invalid_api_key()
    row = db.get(OrganizationKey, match[1])
    same = hmac.compare_digest(
        hash_secret(match[2]), row.secret_hash if row is not None else _NO_HASH
    )
    if row is None or not same or row.revoked_at is not None:
        raise invalid_api_key()
    organization = db.get(Organization, row.organization_id)
    if organization is None:  # pragma: no cover - the foreign key forbids it
        raise invalid_api_key()
    return organization


class OrganizationEntitlements:
    """One organisation's answers at one instant."""

    __slots__ = ("_grants", "_now", "organization")

    def __init__(
        self,
        organization: Organization,
        grants: Sequence[GrantFacts | EntitlementGrant],
        now: datetime,
    ) -> None:
        self.organization = organization
        self._grants = tuple(grants)
        self._now = now

    def check(self, feature: str) -> Access:
        """The answer, as a value. ``KeyError`` for a feature not in the catalog."""
        return to_access(
            feature, resolve_b2b(feature_spec(feature), grants=self._grants, now=self._now)
        )

    def require(self, feature: str) -> Access:
        access = self.check(feature)
        if not access.enabled:
            raise ApiError(
                403,
                "b2b_entitlement_required",
                "This organisation does not have access to this feature",
                details={"feature": feature},
            )
        return access

    def features(self) -> dict[str, Access]:
        return {key: self.check(key) for key in catalog.CATALOG}


def get_organization_entitlements(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_organization_bearer)],
) -> OrganizationEntitlements:
    if not flags.is_enabled(db, KEYS_FLAG, settings):
        raise flags.feature_disabled(KEYS_FLAG)
    _limit_by_address(request)
    organization = authenticate(db, credentials.credentials if credentials else None)
    grants = live_grants(db, now, organization_id=organization.id)
    return OrganizationEntitlements(organization, grants, now)


#: The organisation behind the key, with its answers.
OrganizationDep = Annotated[OrganizationEntitlements, Depends(get_organization_entitlements)]


def require_b2b(feature: str) -> Callable[[OrganizationEntitlements], Access]:
    """Route dependency: the organisation's :class:`Access` to ``feature``, or
    ``403 b2b_entitlement_required``. ``KeyError`` where the route is declared for a
    feature that is not in the catalog."""
    feature_spec(feature)

    def dependency(org: OrganizationDep) -> Access:
        return org.require(feature)

    return dependency
