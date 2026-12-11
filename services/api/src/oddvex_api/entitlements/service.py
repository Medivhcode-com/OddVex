"""The one place that answers "may this caller use feature X".

Every route asks here, signed in or not::

    @router.get("/leak-report")
    def leak_report(ent: EntitlementsDep, ...):
        if ent.check("leak_report.breakdown").enabled:   # never raises for a "no"
            ...

    @router.get("/leak-report/history",
                dependencies=[Depends(require_entitlement("leak_report.history"))])

    access = ent.require("line_notes.live_markers", league=event.league)   # 401 or 403

``require`` and ``require_entitlement`` mean "an account that may use X": a visitor who
is not signed in gets ``401 not_authenticated`` from them even for a feature whose free
column is enabled, so a route behind them never opens to visitors by accident. A part
that visitors may use asks ``ent.check()``, which gives a visitor the free column.

Web and mobile ask the same question through ``GET /v1/me/entitlements`` (built by
:func:`document` from the same :func:`resolve`), so no client holds a rule.

The answer is computed by :func:`resolve` from :mod:`.catalog`, ``users.plan``, the
account's grants and two flags:

* ``premium_gating`` off: nothing is enforced for a signed-in account (a preview). A
  visitor who is not signed in always gets the free column.
* ``entitlement_keys`` off: grants are not read, so only ``users.plan`` decides.

It fails closed: an unknown plan value counts as free; a grant the resolver does not
understand, a grant outside its dates and more live grants than the cap allows (then
every grant) count for nothing, so the plan alone decides. A feature key that is not in
the catalog is a programming error and raises ``KeyError`` (a 500), never a silent "no"
that would hide a paid part from everyone.

Nothing outside this package reads ``user.plan`` to decide anything, reads either flag
or imports :mod:`.catalog` (``tests/test_entitlements_single_place.py``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from fastapi import Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import EntitlementGrant, User
from ..deps import DbDep, NowDep, OptionalUserDep, SettingsDep, not_authenticated
from ..errors import ApiError
from ..flags import service as flags
from . import catalog
from .catalog import NOT_INCLUDED, Entitlement, Feature

logger = logging.getLogger("oddvex.entitlements")

#: Whether plans are enforced at all. Off: a preview for every signed-in account.
GATING_FLAG = "premium_gating"
#: Whether grants (premium, pro, pass) and organisation keys (b2b) are read.
KEYS_FLAG = "entitlement_keys"

#: The most live grants (not revoked, not ended) one account or organisation can hold.
#: ``grants.py`` refuses the next one; the resolver reads at most this many.
MAX_LIVE_GRANTS = 20


# ------------------------------------------------------------------ resolution
@dataclass(frozen=True, slots=True)
class GrantFacts:
    """What the resolver looks at in one stored grant."""

    key: str
    league: str | None
    starts_at: datetime
    ends_at: datetime | None
    revoked_at: datetime | None = None


def is_active(grant: GrantFacts | EntitlementGrant, now: datetime) -> bool:
    """Not revoked, started (inclusive) and not ended (the end is exclusive)."""
    return (
        grant.revoked_at is None
        and grant.starts_at <= now
        and (grant.ends_at is None or now < grant.ends_at)
    )


def counts_for_account(grant: GrantFacts | EntitlementGrant, now: datetime) -> bool:
    """Whether an account's grant gives anything at ``now``: active, and a ``premium`` or
    ``pro`` row without a league or a ``pass`` with a league and an end. Any other row (an
    unknown key, a ``b2b`` row on an account, a malformed pass) gives nothing. The resolver
    and the ``grants`` list of the document both use this, so the list never shows a row
    that does not count."""
    if not is_active(grant, now):
        return False
    if grant.key in ("premium", "pro"):
        return grant.league is None
    if grant.key == "pass":
        return grant.league is not None and grant.ends_at is not None
    if grant.key in catalog.UNLOCK_KEYS:
        return grant.league is None
    return False


def _generosity(entitlement: Entitlement) -> tuple[int, int]:
    """Orders allowances: not enabled < a number (larger is more) < no limit."""
    if not entitlement.enabled:
        return (0, 0)
    if entitlement.limit is None:
        return (2, 0)
    return (1, entitlement.limit)


def _most_generous(held: Iterable[tuple[str, Entitlement]]) -> tuple[str, Entitlement]:
    """The most generous of ``held``; of equals, the first given."""
    best: tuple[str, Entitlement] | None = None
    for name, entitlement in held:
        if best is None or _generosity(entitlement) > _generosity(best[1]):
            best = (name, entitlement)
    if best is None:  # pragma: no cover - "free" is always held
        return "free", NOT_INCLUDED
    return best


@dataclass(frozen=True, slots=True)
class Resolution:
    entitlement: Entitlement
    #: free | premium | pro | pass | unlock | b2b | preview; None when not enabled.
    via: str | None


def _resolution(name: str, entitlement: Entitlement) -> Resolution:
    if not entitlement.enabled:
        return Resolution(NOT_INCLUDED, None)
    return Resolution(entitlement, name)


def resolve(
    feature: Feature,
    *,
    plan: str | None,
    grants: Sequence[GrantFacts | EntitlementGrant] = (),
    now: datetime,
    gating: bool,
    keys_on: bool,
    league: str | None = None,
) -> Resolution:
    """What one caller gets for one feature. Pure; the only place a tier is compared.

    ``plan`` is ``users.plan``, or ``None`` for a visitor who is not signed in.

    1. A visitor gets the free column, whatever the flags say.
    2. ``gating`` off: the most generous of the three user tiers (``via="preview"``).
    3. Otherwise the caller holds ``free``; ``premium`` when ``plan == "premium"``; and,
       when ``keys_on``, what each grant active at ``now`` gives: a ``premium`` or ``pro``
       grant without a league gives that column, a ``pass`` with a league and an end
       gives the premium column when the feature is per-league and ``league`` is the
       pass's league, and an unlock grant (``catalog.UNLOCK_KEYS``) gives the premium
       column of the one feature whose ``unlocked_by`` names it. Any other row gives
       nothing.
    4. The answer is the most generous allowance held. It does not depend on the order
       of the grants. Of equals, the first of free, premium, pro, pass is named.
    """
    if plan is None:
        return _resolution("free", feature.free)
    if not gating:
        _, best = _most_generous((tier, feature.tier(tier)) for tier in catalog.TIERS)
        return _resolution("preview", best)
    held: dict[str, Entitlement] = {"free": feature.free}
    if plan == "premium":
        held["premium"] = feature.premium
    if keys_on:
        for grant in grants:
            if not counts_for_account(grant, now):
                continue
            if grant.key in ("premium", "pro"):
                held[grant.key] = feature.tier(grant.key)
            elif grant.key == "pass" and feature.per_league and league == grant.league:
                held["pass"] = feature.premium
            elif grant.key in catalog.UNLOCK_KEYS and grant.key == feature.unlocked_by:
                held["unlock"] = feature.premium
    order = ("free", "premium", "pro", "pass", "unlock")
    name, best = _most_generous((key, held[key]) for key in order if key in held)
    return _resolution(name, best)


def resolve_b2b(
    feature: Feature, *, grants: Sequence[GrantFacts | EntitlementGrant], now: datetime
) -> Resolution:
    """What an organisation gets: the b2b column while it holds an active ``b2b`` grant,
    nothing otherwise. A preview never applies to an organisation, and no user tier does."""
    if any(g.key == "b2b" and g.league is None and is_active(g, now) for g in grants):
        return _resolution("b2b", feature.b2b)
    return Resolution(NOT_INCLUDED, None)


def feature_spec(key: str) -> Feature:
    try:
        return catalog.CATALOG[key]
    except KeyError:
        raise KeyError(f"unknown entitlement feature {key!r}") from None


def required_plan(feature: str) -> str | None:
    """The first user tier that includes ``feature``."""
    spec = feature_spec(feature)
    return next((tier for tier in catalog.TIERS if spec.tier(tier).enabled), None)


# ---------------------------------------------------------------------- answers
@dataclass(frozen=True, slots=True)
class Access:
    """The answer for one feature. Read ``.enabled``; ``if access:`` is an error."""

    feature: str
    enabled: bool
    #: The numeric allowance: ``None`` for no limit, and 0 when not enabled, so
    #: arithmetic on a refusal also refuses.
    limit: int | None
    #: free | premium | pro | pass | b2b | preview; None when not enabled.
    via: str | None

    def __bool__(self) -> bool:
        raise TypeError("an Access has no truth value: read .enabled")


def to_access(feature: str, resolution: Resolution) -> Access:
    granted = resolution.entitlement
    if not granted.enabled:
        return Access(feature, False, 0, None)
    return Access(feature, True, granted.limit, resolution.via)


def allowance_reached(access: Access) -> ApiError:
    """The refusal for a caller who has used all of a numeric allowance.

    This package does not count uses. The item that does (F01's daily cap) takes one use
    with a single conditional ``UPDATE ... WHERE used < :limit`` and raises this when no
    row changed, so two simultaneous requests cannot both take the last one.
    ``required_plan`` is the first user tier with a more generous allowance, or null.
    """
    spec = feature_spec(access.feature)
    have = _generosity(Entitlement(access.enabled, access.limit if access.enabled else None))
    more = next((t for t in catalog.TIERS if _generosity(spec.tier(t)) > have), None)
    return ApiError(
        403,
        "allowance_reached",
        "You have used all of this that your plan includes",
        details={"feature": access.feature, "limit": access.limit, "required_plan": more},
    )


class Entitlements:
    """One caller's answers at one instant. Built once per request (:data:`EntitlementsDep`)
    or by :func:`entitlements_of` outside a request."""

    __slots__ = ("_gating", "_grants", "_keys_on", "_now", "_plan")

    def __init__(
        self,
        *,
        plan: str | None,
        grants: Sequence[GrantFacts | EntitlementGrant] = (),
        now: datetime,
        gating: bool,
        keys_on: bool,
    ) -> None:
        self._plan = plan
        self._grants = tuple(grants)
        self._now = now
        self._gating = gating
        self._keys_on = keys_on

    @property
    def signed_in(self) -> bool:
        return self._plan is not None

    @property
    def plan(self) -> str | None:
        """``users.plan`` of the caller; ``None`` for a visitor who is not signed in."""
        return self._plan

    @property
    def preview(self) -> bool:
        """True when nothing is enforced for this caller: signed in, gating off."""
        return self.signed_in and not self._gating

    @property
    def keys_on(self) -> bool:
        return self._keys_on

    @property
    def active_grants(self) -> tuple[GrantFacts | EntitlementGrant, ...]:
        """The grants that count now (:func:`counts_for_account`), oldest start first;
        empty while the keys flag is off."""
        active = (
            [g for g in self._grants if counts_for_account(g, self._now)] if self._keys_on else []
        )
        return tuple(sorted(active, key=lambda g: (g.starts_at, g.key, g.league or "")))

    def check(self, feature: str, *, league: str | None = None) -> Access:
        """The answer, as a value. Never raises for a "no". ``KeyError`` for a feature
        that is not in the catalog. ``league`` matters only for a per-league feature:
        without it a pass does not count."""
        return to_access(
            feature,
            resolve(
                feature_spec(feature),
                plan=self._plan,
                grants=self._grants,
                now=self._now,
                gating=self._gating,
                keys_on=self._keys_on,
                league=league,
            ),
        )

    def require_open(self, feature: str, *, league: str | None = None) -> Access:
        """For a part open to visitors (F07's public explanations): the answer, or ``403
        plan_required`` for a visitor and an account alike when it is not enabled. A visitor
        gets the free column, as with :meth:`check`."""
        access = self.check(feature, league=league)
        if access.enabled:
            return access
        raise ApiError(
            403,
            "plan_required",
            "Your plan does not include this feature",
            details={
                "feature": feature,
                "plan": self._plan,
                "required_plan": required_plan(feature),
            },
        )

    def require(self, feature: str, *, league: str | None = None) -> Access:
        """The answer for a signed-in account that may use ``feature``, or a refusal:
        ``401 not_authenticated`` for every visitor, even where the free column is
        enabled (``require`` implies an account, as it did before P0.3; a part open to
        visitors asks :meth:`check`), ``403 plan_required`` for an account."""
        access = self.check(feature, league=league)
        if self._plan is None:
            raise not_authenticated()
        if access.enabled:
            return access
        raise ApiError(
            403,
            "plan_required",
            "Your plan does not include this feature",
            details={
                "feature": feature,
                "plan": self._plan,
                "required_plan": required_plan(feature),
            },
        )


def live_grants(
    db: Session, now: datetime, *, user_id: str | None = None, organization_id: str | None = None
) -> list[EntitlementGrant]:
    """The grants of one account or one organisation that are not revoked and not ended.
    At most :data:`MAX_LIVE_GRANTS`: the route that adds one refuses beyond that, so more
    can only come from a direct write to the table, and then none of them counts."""
    if (user_id is None) == (organization_id is None):
        raise ValueError("exactly one of user_id, organization_id")
    holder = (
        EntitlementGrant.user_id == user_id
        if user_id is not None
        else EntitlementGrant.organization_id == organization_id
    )
    rows = list(
        db.scalars(
            select(EntitlementGrant)
            .where(
                holder,
                EntitlementGrant.revoked_at.is_(None),
                or_(EntitlementGrant.ends_at.is_(None), EntitlementGrant.ends_at > now),
            )
            .limit(MAX_LIVE_GRANTS + 1)
        )
    )
    if len(rows) > MAX_LIVE_GRANTS:
        logger.warning(
            "entitlement_grants_over_cap",
            extra={"holder": "user" if user_id is not None else "organization"},
        )
        return []
    return rows


def entitlements_of(
    db: Session, user: User | None, now: datetime, settings: Settings | None = None
) -> Entitlements:
    """The answers for ``user`` (``None``: a visitor) at ``now``. Two primary-key reads
    of ``feature_flags`` and, for an account while ``entitlement_keys`` is on, one read
    of its live grants."""
    gating = flags.is_enabled(db, GATING_FLAG, settings)
    keys_on = flags.is_enabled(db, KEYS_FLAG, settings)
    grants = live_grants(db, now, user_id=user.id) if user is not None and keys_on else []
    return Entitlements(
        plan=None if user is None else user.plan,
        grants=grants,
        now=now,
        gating=gating,
        keys_on=keys_on,
    )


def get_entitlements(
    user: OptionalUserDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Entitlements:
    return entitlements_of(db, user, now, settings)


#: The helper as a FastAPI dependency. It does not require sign-in: ``check()`` gives a
#: visitor the free column, and ``require()`` answers a visitor 401.
EntitlementsDep = Annotated[Entitlements, Depends(get_entitlements)]


def require_entitlement(feature: str) -> Callable[[Entitlements], Access]:
    """Route dependency for a feature that is not per-league: the signed-in caller's
    :class:`Access`, or ``401 not_authenticated`` (every visitor) / ``403 plan_required``.

    Raises where the route is declared: ``KeyError`` for a feature that is not in the
    catalog, ``ValueError`` for a per-league one (the route knows the league, so it
    calls ``ent.require(feature, league=...)`` itself).
    """
    if feature_spec(feature).per_league:
        raise ValueError(
            f"{feature!r} is per-league: call ent.require({feature!r}, league=...) in the route"
        )

    def dependency(ent: EntitlementsDep) -> Access:
        return ent.require(feature)

    return dependency


def require_open_entitlement(feature: str) -> Callable[[Entitlements], Access]:
    """Route dependency for a part open to visitors who are not signed in: the caller's
    :class:`Access` from :meth:`Entitlements.check` (a visitor gets the free column), or
    ``403 plan_required`` when the feature is not enabled for the caller (``plan`` null
    for a visitor), the same body :meth:`Entitlements.require` gives an account.

    Raises where the route is declared: ``KeyError`` for a feature that is not in the
    catalog, ``ValueError`` for a per-league one."""
    if feature_spec(feature).per_league:
        raise ValueError(f"{feature!r} is per-league: check it in the route")

    def dependency(ent: EntitlementsDep) -> Access:
        access = ent.check(feature)
        if access.enabled:
            return access
        raise ApiError(
            403,
            "plan_required",
            "Your plan does not include this feature",
            details={
                "feature": feature,
                "plan": ent.plan,
                "required_plan": required_plan(feature),
            },
        )

    return dependency


# ------------------------------------------------- the document clients read
@dataclass(frozen=True, slots=True)
class FeatureAnswer:
    answer: Entitlement
    #: league -> answer, only where a pass makes it differ from ``answer``.
    by_league: dict[str, Entitlement]


def document(ent: Entitlements) -> dict[str, FeatureAnswer]:
    """Every catalog feature answered for one caller, as ``GET /v1/me/entitlements``
    sends it. ``by_league`` has an entry only for a per-league feature and a league the
    account holds an active pass for, and only when the answer there differs from the
    account-wide one, so a client reads ``by_league[league]`` if present, else the
    account-wide answer, and gets what :meth:`Entitlements.require` gives."""
    leagues = sorted({g.league for g in ent.active_grants if g.key == "pass" and g.league})
    answers: dict[str, FeatureAnswer] = {}
    for key, spec in catalog.CATALOG.items():
        base = ent.check(key)
        by_league: dict[str, Entitlement] = {}
        if spec.per_league:
            for league in leagues:
                there = ent.check(key, league=league)
                if (there.enabled, there.limit) != (base.enabled, base.limit):
                    by_league[league] = _wire(there)
        answers[key] = FeatureAnswer(_wire(base), by_league)
    return answers


def _wire(access: Access) -> Entitlement:
    """On the wire a feature that is not enabled has ``limit: null``, as before."""
    return Entitlement(access.enabled, access.limit if access.enabled else None)
