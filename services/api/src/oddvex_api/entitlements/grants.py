"""Grants, organisations and organisation keys: the rules for creating and ending them.

Everything here is done by an administrator through ``admin_router.py`` and is audited
there. Nothing here is a purchase: no price, no payment, no renewal.

What is stored is bounded:

* an account or an organisation holds at most :data:`MAX_LIVE_GRANTS` live grants (not
  revoked, not ended) and :data:`MAX_GRANT_ROWS` grant rows in all, history included;
* there are at most :data:`MAX_ORGANIZATIONS` organisations;
* an organisation has at most :data:`MAX_ACTIVE_KEYS` keys that are not revoked and
  :data:`MAX_KEY_ROWS` key rows in all.

Each limit is answered with ``409``. Nothing is pruned: a row is removed only with its
account or organisation. A holder that reaches :data:`MAX_GRANT_ROWS` (one hundred
administrator actions on one account) can be given nothing more; that is deliberate
until the Founder decides how long grant history is kept (OQ-33).

The routes lock the account's or the organisation's row before they count, so the
per-holder limits hold when two requests arrive together. The number of organisations is
counted without a lock: two administrators creating one at the same instant can pass
the limit by one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import EntitlementGrant, Organization, OrganizationKey, User
from ..errors import ApiError, not_found
from ..textnorm import fold
from .organizations import new_key
from .service import MAX_LIVE_GRANTS, is_active

MAX_GRANT_ROWS = 100
MAX_ORGANIZATIONS = 200
MAX_ACTIVE_KEYS = 5
MAX_KEY_ROWS = 50

USER_KEYS = ("premium", "pro", "pass", "records_unlock")
ORGANIZATION_KEYS = ("b2b",)
GrantKey = Literal["premium", "pro", "pass", "b2b", "records_unlock"]
GrantState = Literal["scheduled", "active", "ended", "revoked"]


# ---------------------------------------------------------------------- schemas
class GrantCreate(BaseModel):
    # An unknown field is refused, so a misspelt ``ends_at`` cannot make a grant with no end.
    model_config = ConfigDict(extra="forbid")

    user_id: str | None = Field(default=None, min_length=1, max_length=32)
    organization_id: str | None = Field(default=None, min_length=1, max_length=32)
    key: GrantKey
    league: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        description="The league of a pass, as `GET /v1/leagues` names it. Only for `pass`.",
    )
    starts_at: AwareDatetime | None = Field(
        default=None, description="Inclusive. Defaults to now. Can be in the past."
    )
    ends_at: AwareDatetime | None = Field(
        default=None,
        description="Exclusive, and later than now. Omitted: no end. A pass needs one.",
    )

    @model_validator(mode="after")
    def _consistent(self) -> GrantCreate:
        if (self.user_id is None) == (self.organization_id is None):
            raise ValueError("give exactly one of user_id and organization_id")
        allowed = USER_KEYS if self.user_id is not None else ORGANIZATION_KEYS
        if self.key not in allowed:
            holder = "an account" if self.user_id is not None else "an organisation"
            raise ValueError(f"{holder} can be given: {', '.join(allowed)}")
        if self.key == "pass":
            if self.league is None or self.ends_at is None:
                raise ValueError("a pass needs a league and ends_at")
        elif self.league is not None:
            raise ValueError("only a pass has a league")
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.ends_at <= self.starts_at
        ):
            raise ValueError("ends_at must be later than starts_at")
        return self


class GrantOut(BaseModel):
    id: str
    user_id: str | None
    organization_id: str | None
    key: str
    league: str | None
    starts_at: datetime
    ends_at: datetime | None
    state: GrantState = Field(description="At the time of this response.")
    created_at: datetime
    created_by: str
    revoked_at: datetime | None
    revoked_by: str | None


class GrantListOut(BaseModel):
    total: int
    grants: list[GrantOut]


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)


class OrganizationOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    active_keys: int = Field(description="Keys that are not revoked.")
    b2b_active: bool = Field(description="Whether a b2b grant is active now.")


class OrganizationListOut(BaseModel):
    total: int
    organizations: list[OrganizationOut]


class OrganizationKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80, description="What the key is for.")


class OrganizationKeyOut(BaseModel):
    id: str
    organization_id: str
    label: str
    created_at: datetime
    created_by: str = Field(description="The administrator who issued the key.")
    revoked_at: datetime | None
    revoked_by: str | None = Field(description="The administrator who revoked the key.")


class OrganizationKeyIssuedOut(OrganizationKeyOut):
    key: str = Field(
        description=(
            "The key, shown this one time. Only its hash is stored, so it cannot be "
            "shown again: issue another key if it is lost."
        )
    )


# ---------------------------------------------------------------------- helpers
def invalid(field: str, message: str, kind: str) -> ApiError:
    """A 422 in the shape of the validation handler, for a rule that needs the clock or
    the database."""
    return ApiError(
        422,
        "validation_error",
        "Request validation failed",
        details=[{"loc": ["body", field], "message": message, "type": kind}],
    )


def state_of(grant: EntitlementGrant, now: datetime) -> GrantState:
    if grant.revoked_at is not None:
        return "revoked"
    if now < grant.starts_at:
        return "scheduled"
    if grant.ends_at is not None and now >= grant.ends_at:
        return "ended"
    return "active"


def grant_out(grant: EntitlementGrant, now: datetime) -> GrantOut:
    return GrantOut(
        id=grant.id,
        user_id=grant.user_id,
        organization_id=grant.organization_id,
        key=grant.key,
        league=grant.league,
        starts_at=grant.starts_at,
        ends_at=grant.ends_at,
        state=state_of(grant, now),
        created_at=grant.created_at,
        created_by=grant.created_by,
        revoked_at=grant.revoked_at,
        revoked_by=grant.revoked_by,
    )


def _count(db: Session, model: type, *where: ColumnElement[bool]) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _live(now: datetime) -> ColumnElement[bool]:
    return EntitlementGrant.revoked_at.is_(None) & or_(
        EntitlementGrant.ends_at.is_(None), EntitlementGrant.ends_at > now
    )


def lock_organization(db: Session, organization_id: str) -> Organization:
    """The organisation, its row locked until the transaction ends; 404 without one."""
    row = db.scalars(
        select(Organization).where(Organization.id == organization_id).with_for_update()
    ).one_or_none()
    if row is None:
        raise not_found("Organization", organization_id)
    return row


# ----------------------------------------------------------------------- grants
def create_grant(
    db: Session, body: GrantCreate, admin_id: str, now: datetime, leagues: set[str]
) -> EntitlementGrant:
    """Add a grant. Flushed, not committed."""
    holder: ColumnElement[bool]
    if body.user_id is not None:
        locked = db.scalars(
            select(User.id).where(User.id == body.user_id).with_for_update()
        ).one_or_none()
        if locked is None:
            raise not_found("User", body.user_id)
        holder = EntitlementGrant.user_id == body.user_id
    else:
        assert body.organization_id is not None  # the model allows exactly one
        lock_organization(db, body.organization_id)
        holder = EntitlementGrant.organization_id == body.organization_id
    if body.league is not None and body.league not in leagues:
        raise invalid("league", "Not a league this service has", "unknown_league")
    starts_at = body.starts_at or now
    if body.ends_at is not None and body.ends_at <= now:
        raise invalid("ends_at", "ends_at must be later than now", "ends_in_the_past")
    if body.ends_at is not None and body.ends_at <= starts_at:
        raise invalid("ends_at", "ends_at must be later than starts_at", "ends_before_start")
    if _count(db, EntitlementGrant, holder, _live(now)) >= MAX_LIVE_GRANTS:
        raise ApiError(
            409,
            "grant_limit_reached",
            f"At most {MAX_LIVE_GRANTS} grants that have not ended. Revoke one first.",
        )
    if _count(db, EntitlementGrant, holder) >= MAX_GRANT_ROWS:
        raise ApiError(
            409,
            "grant_limit_reached",
            f"At most {MAX_GRANT_ROWS} grants in all, history included.",
        )
    grant = EntitlementGrant(
        user_id=body.user_id,
        organization_id=body.organization_id,
        key=body.key,
        league=body.league,
        starts_at=starts_at,
        ends_at=body.ends_at,
        created_at=now,
        created_by=admin_id,
    )
    db.add(grant)
    db.flush()
    return grant


def revoke_grant(
    db: Session, grant_id: str, admin_id: str, now: datetime
) -> tuple[EntitlementGrant, bool]:
    """Revoke a grant. Returns it and whether this call changed it. Not committed."""
    grant = db.get(EntitlementGrant, grant_id)
    if grant is None:
        raise not_found("Grant", grant_id)
    if grant.revoked_at is not None:
        return grant, False
    grant.revoked_at = now
    grant.revoked_by = admin_id
    return grant, True


def list_grants(
    db: Session,
    now: datetime,
    *,
    user_id: str | None,
    organization_id: str | None,
    live_only: bool,
    limit: int,
    offset: int,
) -> tuple[int, list[EntitlementGrant]]:
    where: list[ColumnElement[bool]] = []
    if user_id is not None:
        where.append(EntitlementGrant.user_id == user_id)
    if organization_id is not None:
        where.append(EntitlementGrant.organization_id == organization_id)
    if live_only:
        where.append(_live(now))
    rows = db.scalars(
        select(EntitlementGrant)
        .where(*where)
        .order_by(EntitlementGrant.created_at.desc(), EntitlementGrant.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return _count(db, EntitlementGrant, *where), list(rows)


# ---------------------------------------------------------------- organisations
def organization_exists() -> ApiError:
    return ApiError(409, "organization_exists", "An organisation with this name exists")


def create_organization(db: Session, name: str, admin_id: str, now: datetime) -> Organization:
    """Add an organisation. Flushed, not committed.

    Names are compared after folding case and spacing (``textnorm.fold``). The unique
    index on that folded key is the only duplicate check, so a duplicate created by
    another administrator at the same instant is refused the same way, ``409``."""
    shown = " ".join(name.split())
    key = fold(shown)
    if not key:
        raise invalid("name", "The name cannot be blank", "blank_name")
    if len(key) > 255:
        raise invalid("name", "The name is too long", "name_too_long")
    if _count(db, Organization) >= MAX_ORGANIZATIONS:
        raise ApiError(
            409, "organization_limit_reached", f"At most {MAX_ORGANIZATIONS} organisations."
        )
    organization = Organization(name=shown, name_key=key, created_at=now, created_by=admin_id)
    db.add(organization)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise organization_exists() from None
    return organization


def organization_outs(
    db: Session, organizations: list[Organization], now: datetime
) -> list[OrganizationOut]:
    ids = [o.id for o in organizations]
    keys: dict[str, int] = {}
    active: set[str] = set()
    if ids:
        keys = {
            organization_id: int(count)
            for organization_id, count in db.execute(
                select(OrganizationKey.organization_id, func.count())
                .where(
                    OrganizationKey.organization_id.in_(ids), OrganizationKey.revoked_at.is_(None)
                )
                .group_by(OrganizationKey.organization_id)
            )
        }
        grants = db.scalars(
            select(EntitlementGrant).where(
                EntitlementGrant.organization_id.in_(ids),
                EntitlementGrant.key == "b2b",
                _live(now),
            )
        )
        active = {g.organization_id for g in grants if g.organization_id and is_active(g, now)}
    return [
        OrganizationOut(
            id=o.id,
            name=o.name,
            created_at=o.created_at,
            active_keys=keys.get(o.id, 0),
            b2b_active=o.id in active,
        )
        for o in organizations
    ]


def list_organizations(db: Session, limit: int, offset: int) -> tuple[int, list[Organization]]:
    rows = db.scalars(
        select(Organization)
        .order_by(Organization.created_at.desc(), Organization.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return _count(db, Organization), list(rows)


def key_out(key: OrganizationKey) -> dict[str, Any]:
    return {
        "id": key.id,
        "organization_id": key.organization_id,
        "label": key.label,
        "created_at": key.created_at,
        "created_by": key.created_by,
        "revoked_at": key.revoked_at,
        "revoked_by": key.revoked_by,
    }


def issue_key(
    db: Session, organization_id: str, label: str, admin_id: str, now: datetime
) -> tuple[OrganizationKey, str]:
    """Issue a key. Returns the row and the key text (the only time it exists outside
    the caller). Flushed, not committed."""
    shown = " ".join(label.split())
    if not shown:
        raise invalid("label", "The label cannot be blank", "blank_label")
    lock_organization(db, organization_id)
    mine = OrganizationKey.organization_id == organization_id
    if _count(db, OrganizationKey, mine, OrganizationKey.revoked_at.is_(None)) >= MAX_ACTIVE_KEYS:
        raise ApiError(
            409,
            "key_limit_reached",
            f"At most {MAX_ACTIVE_KEYS} keys that are not revoked. Revoke one first.",
        )
    if _count(db, OrganizationKey, mine) >= MAX_KEY_ROWS:
        raise ApiError(
            409, "key_limit_reached", f"At most {MAX_KEY_ROWS} keys in all, revoked ones included."
        )
    key_id, secret_hash, text = new_key()
    row = OrganizationKey(
        id=key_id,
        organization_id=organization_id,
        secret_hash=secret_hash,
        label=shown,
        created_at=now,
        created_by=admin_id,
    )
    db.add(row)
    db.flush()
    return row, text


def revoke_key(
    db: Session, key_id: str, admin_id: str, now: datetime
) -> tuple[OrganizationKey, bool]:
    """Revoke a key, recording who did it (as a grant records it). Returns it and whether
    this call changed it. Not committed."""
    row = db.get(OrganizationKey, key_id)
    if row is None:
        raise not_found("Organization key", key_id)
    if row.revoked_at is not None:
        return row, False
    row.revoked_at = now
    row.revoked_by = admin_id
    return row, True
