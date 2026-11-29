"""What the caller may use: the document web and mobile read, and the same for an
organisation key. Both are built by :mod:`.service` from the one resolver."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from ..deps import CurrentUserDep
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ErrorResponse
from . import service
from .organizations import OrganizationDep
from .service import EntitlementsDep

router = APIRouter(tags=["auth"])


class LeagueEntitlementOut(BaseModel):
    enabled: bool
    limit: int | None = Field(
        default=None, description="Numeric allowance, for features that have one."
    )


class EntitlementOut(BaseModel):
    enabled: bool
    limit: int | None = Field(
        default=None, description="Numeric allowance, for features that have one."
    )
    by_league: dict[str, LeagueEntitlementOut] | None = Field(
        default=None,
        description=(
            "Present only where a pass makes the answer for one league differ from the "
            "answer above: league key to the answer for that league. For a feature used "
            "in one league, read `by_league[league]` if it is there, else `enabled`."
        ),
    )


class ActiveGrantOut(BaseModel):
    key: str = Field(description="premium, pro or pass.")
    league: str | None = Field(default=None, description="The league of a pass.")
    starts_at: datetime
    ends_at: datetime | None = Field(
        default=None, description="Exclusive: the grant no longer counts from this instant."
    )


class EntitlementsOut(BaseModel):
    plan: Literal["free", "premium"]
    preview: bool = Field(
        description=(
            "True while plans are not enforced (flag `premium_gating` is off): every "
            "feature is enabled for every plan."
        )
    )
    features: dict[str, EntitlementOut]
    grants: list[ActiveGrantOut] | None = Field(
        default=None,
        description=(
            "What an administrator has given this account and is active now. Present "
            "only while the `entitlement_keys` flag is on. At most 20."
        ),
    )


@router.get(
    "/me/entitlements",
    response_model=EntitlementsOut,
    response_model_exclude_unset=True,
    operation_id="get_entitlements",
    summary="Your plan and what it includes",
    description=(
        'The answer to "may I use feature X" for every feature, computed by the same '
        "code the API's own routes ask. There is no billing and no purchase route: a "
        "plan, Pro or a pass can only be given by an administrator. While `preview` is "
        "true nothing is gated. `grants` and `by_league` appear only while the "
        "`entitlement_keys` flag is on."
    ),
    responses=AUTH_ERROR_RESPONSES,
)
def get_entitlements(user: CurrentUserDep, ent: EntitlementsDep) -> EntitlementsOut:
    features: dict[str, EntitlementOut] = {}
    for key, feature in service.document(ent).items():
        out = EntitlementOut(enabled=feature.answer.enabled, limit=feature.answer.limit)
        if feature.by_league:
            out.by_league = {
                league: LeagueEntitlementOut(enabled=answer.enabled, limit=answer.limit)
                for league, answer in feature.by_league.items()
            }
        features[key] = out
    body = EntitlementsOut(
        plan=user.plan,  # type: ignore[arg-type]
        preview=ent.preview,
        features=features,
    )
    if ent.keys_on:
        body.grants = [
            ActiveGrantOut(
                key=grant.key, league=grant.league, starts_at=grant.starts_at, ends_at=grant.ends_at
            )
            for grant in ent.active_grants
        ]
    return body


# ---------------------------------------------------------------- organisations
class OrganizationRefOut(BaseModel):
    id: str
    name: str


class OrganizationEntitlementsOut(BaseModel):
    organization: OrganizationRefOut
    features: dict[str, LeagueEntitlementOut]


_B2B_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "The organisation key is missing or not valid"},
    404: {"model": ErrorResponse, "description": "The `entitlement_keys` flag is off"},
    **RATE_LIMIT_RESPONSE,
}


@router.get(
    "/b2b/entitlements",
    response_model=OrganizationEntitlementsOut,
    operation_id="get_organization_entitlements",
    tags=["b2b"],
    summary="What an organisation key includes",
    description=(
        "For an organisation key (`Authorization: Bearer ovk_...`), not a user token. "
        "Every feature is off unless the organisation holds an active `b2b` grant and the "
        "feature has a b2b allowance. Behind the `entitlement_keys` flag; limited per "
        "client address like the sign-in routes. No data route for organisations exists "
        "yet."
    ),
    responses=_B2B_RESPONSES,
)
def get_organization_entitlements(
    org: OrganizationDep, response: Response
) -> OrganizationEntitlementsOut:
    response.headers["Cache-Control"] = "no-store"
    return OrganizationEntitlementsOut(
        organization=OrganizationRefOut(id=org.organization.id, name=org.organization.name),
        features={
            key: LeagueEntitlementOut(
                enabled=access.enabled, limit=access.limit if access.enabled else None
            )
            for key, access in org.features().items()
        },
    )
