"""Administrator routes for grants, organisations and organisation keys (P0.3).

Each route checks the administrator role first (``401`` or ``403``) and then the
``entitlement_keys`` flag (``404 feature_disabled`` while it is off). Every change is
written to the audit log with the acting administrator; a key's secret is never in an
audit entry. Nothing here takes or records a payment.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response

from ..api.admin import audit_admin_read
from ..db import User
from ..deps import AdminDep, DbDep, NowDep, ProviderDep, SettingsDep, write_audit
from ..errors import AUTH_ERROR_RESPONSES, ErrorResponse
from ..flags import service as flags
from . import grants
from .grants import (
    GrantCreate,
    GrantListOut,
    GrantOut,
    OrganizationCreate,
    OrganizationKeyCreate,
    OrganizationKeyIssuedOut,
    OrganizationKeyOut,
    OrganizationListOut,
    OrganizationOut,
)
from .service import KEYS_FLAG

_RESPONSES: dict[int | str, dict[str, Any]] = {
    **AUTH_ERROR_RESPONSES,
    403: {"model": ErrorResponse, "description": "Administrator role required"},
    404: {
        "model": ErrorResponse,
        "description": "The `entitlement_keys` flag is off, or the resource was not found",
    },
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "A limit is reached, or the name is taken"}
}

router = APIRouter(prefix="/admin", tags=["admin"], responses=_RESPONSES)


def keys_admin(admin: AdminDep, db: DbDep, settings: SettingsDep) -> User:
    """An administrator, and the flag on. The role is checked first, so a caller who is
    not an administrator learns nothing about the flag."""
    if not flags.is_enabled(db, KEYS_FLAG, settings):
        raise flags.feature_disabled(KEYS_FLAG)
    return admin


KeysAdminDep = Annotated[User, Depends(keys_admin)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


# ----------------------------------------------------------------------- grants
@router.post(
    "/grants",
    response_model=GrantOut,
    status_code=201,
    operation_id="admin_create_grant",
    summary="Give an account or an organisation an entitlement key",
    description=(
        "An account can be given `premium`, `pro` or a one-league `pass`; an organisation "
        "`b2b`. Nothing is bought and no price is involved: this is the only way these "
        "keys exist. `starts_at` is inclusive and `ends_at` exclusive. Behind the "
        "`entitlement_keys` flag. Audited as `admin.grant_created`."
    ),
    responses=_CONFLICT,
)
def admin_create_grant(
    body: GrantCreate,
    admin: KeysAdminDep,
    db: DbDep,
    now: NowDep,
    provider: ProviderDep,
    request: Request,
) -> GrantOut:
    leagues = {league.key for league in provider.list_leagues()}
    grant = grants.create_grant(db, body, admin.id, now, leagues)
    details: dict[str, Any] = {
        "holder": "user" if grant.user_id else "organization",
        "holder_id": grant.user_id or grant.organization_id,
        "key": grant.key,
        "league": grant.league,
        "starts_at": grant.starts_at.isoformat(),
        "ends_at": grant.ends_at.isoformat() if grant.ends_at else None,
    }
    write_audit(
        db,
        request,
        "admin.grant_created",
        user_id=admin.id,
        entity_type="entitlement_grant",
        entity_id=grant.id,
        details=details,
    )
    db.commit()
    return grants.grant_out(grant, now)


@router.get(
    "/grants",
    response_model=GrantListOut,
    operation_id="admin_list_grants",
    summary="Grants, newest first",
    description=(
        "All grants, or those of one account (`user_id`) or one organisation "
        "(`organization_id`). `live_only` leaves out the revoked and the ended. Behind "
        "the `entitlement_keys` flag. Each call is recorded in the audit log as "
        "`admin.read`."
    ),
)
def admin_list_grants(
    admin: KeysAdminDep,
    db: DbDep,
    now: NowDep,
    request: Request,
    user_id: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    organization_id: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    live_only: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> GrantListOut:
    total, rows = grants.list_grants(
        db,
        now,
        user_id=user_id,
        organization_id=organization_id,
        live_only=live_only,
        limit=limit,
        offset=offset,
    )
    out = GrantListOut(total=total, grants=[grants.grant_out(row, now) for row in rows])
    audit_admin_read(db, request, admin.id, "entitlement_grants")
    return out


@router.post(
    "/grants/{grant_id}/revoke",
    response_model=GrantOut,
    operation_id="admin_revoke_grant",
    summary="Revoke a grant",
    description=(
        "The grant stops counting at once and stays on record. Revoking it again changes "
        "nothing. Behind the `entitlement_keys` flag. Audited as `admin.grant_revoked`."
    ),
)
def admin_revoke_grant(
    grant_id: str, admin: KeysAdminDep, db: DbDep, now: NowDep, request: Request
) -> GrantOut:
    grant, changed = grants.revoke_grant(db, grant_id, admin.id, now)
    if changed:
        write_audit(
            db,
            request,
            "admin.grant_revoked",
            user_id=admin.id,
            entity_type="entitlement_grant",
            entity_id=grant.id,
            details={
                "holder": "user" if grant.user_id else "organization",
                "holder_id": grant.user_id or grant.organization_id,
                "key": grant.key,
            },
        )
        db.commit()
    return grants.grant_out(grant, now)


# ---------------------------------------------------------------- organisations
@router.post(
    "/organizations",
    response_model=OrganizationOut,
    status_code=201,
    operation_id="admin_create_organization",
    summary="Create an organisation",
    description=(
        "An organisation is a name that keys and a `b2b` grant belong to. Names are "
        "compared without regard to case or spacing. Behind the `entitlement_keys` flag. "
        "Audited as `admin.organization_created`."
    ),
    responses=_CONFLICT,
)
def admin_create_organization(
    body: OrganizationCreate, admin: KeysAdminDep, db: DbDep, now: NowDep, request: Request
) -> OrganizationOut:
    organization = grants.create_organization(db, body.name, admin.id, now)
    write_audit(
        db,
        request,
        "admin.organization_created",
        user_id=admin.id,
        entity_type="organization",
        entity_id=organization.id,
        details={"name": organization.name},
    )
    db.commit()
    return grants.organization_outs(db, [organization], now)[0]


@router.get(
    "/organizations",
    response_model=OrganizationListOut,
    operation_id="admin_list_organizations",
    summary="Organisations, newest first",
    description=(
        "Behind the `entitlement_keys` flag. Each call is recorded in the audit log as "
        "`admin.read`."
    ),
)
def admin_list_organizations(
    admin: KeysAdminDep,
    db: DbDep,
    now: NowDep,
    request: Request,
    limit: Limit = 50,
    offset: Offset = 0,
) -> OrganizationListOut:
    total, rows = grants.list_organizations(db, limit, offset)
    out = OrganizationListOut(total=total, organizations=grants.organization_outs(db, rows, now))
    audit_admin_read(db, request, admin.id, "organizations")
    return out


@router.post(
    "/organizations/{organization_id}/keys",
    response_model=OrganizationKeyIssuedOut,
    status_code=201,
    operation_id="admin_issue_organization_key",
    summary="Issue a key for an organisation",
    description=(
        "The response is the only time the key is shown: only its hash is stored. Behind "
        "the `entitlement_keys` flag. Audited as `admin.organization_key_issued`, without "
        "the key."
    ),
    responses=_CONFLICT,
)
def admin_issue_organization_key(
    organization_id: str,
    body: OrganizationKeyCreate,
    admin: KeysAdminDep,
    db: DbDep,
    now: NowDep,
    request: Request,
    response: Response,
) -> OrganizationKeyIssuedOut:
    row, text = grants.issue_key(db, organization_id, body.label, admin.id, now)
    details: dict[str, Any] = {"organization_id": organization_id, "label": row.label}
    write_audit(
        db,
        request,
        "admin.organization_key_issued",
        user_id=admin.id,
        entity_type="organization_key",
        entity_id=row.id,
        details=details,
    )
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return OrganizationKeyIssuedOut(**grants.key_out(row), key=text)


@router.post(
    "/organization-keys/{key_id}/revoke",
    response_model=OrganizationKeyOut,
    operation_id="admin_revoke_organization_key",
    summary="Revoke an organisation key",
    description=(
        "The key stops working at once. Revoking it again changes nothing. Behind the "
        "`entitlement_keys` flag. Audited as `admin.organization_key_revoked`."
    ),
)
def admin_revoke_organization_key(
    key_id: str, admin: KeysAdminDep, db: DbDep, now: NowDep, request: Request
) -> OrganizationKeyOut:
    row, changed = grants.revoke_key(db, key_id, admin.id, now)
    if changed:
        write_audit(
            db,
            request,
            "admin.organization_key_revoked",
            user_id=admin.id,
            entity_type="organization_key",
            entity_id=row.id,
            details={"organization_id": row.organization_id},
        )
        db.commit()
    return OrganizationKeyOut(**grants.key_out(row))
