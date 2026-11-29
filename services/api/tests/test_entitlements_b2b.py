"""P0.3: the organisation (b2b) key. Who an organisation is, how its key is checked, and
that the key's secret is shown once and kept nowhere."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import AuditLog, Organization, OrganizationKey
from oddvex_api.entitlements import catalog, grants
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature
from oddvex_api.entitlements.organizations import require_b2b
from oddvex_api.entitlements.service import Access

from .conftest import ADMIN_EMAIL, AppFactory, admin_headers, register, set_flag
from .fakes import ControlledProvider

T0 = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
Headers = dict[str, str]
B2B = Feature(free=NOT_INCLUDED, premium=NOT_INCLUDED, pro=NOT_INCLUDED, b2b=Entitlement(True, 500))
USER_ONLY = Feature(free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True))


class Env:
    def __init__(self, client: TestClient, provider: ControlledProvider, admin: Headers) -> None:
        self.client = client
        self.provider = provider
        self.admin = admin

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.client.post(path, json=body, headers=self.admin)

    def organization(self, name: str) -> str:
        response = self.post("/v1/admin/organizations", {"name": name})
        assert response.status_code == 201, response.text
        return response.json()["id"]  # type: ignore[no-any-return]

    def key(self, organization_id: str, label: str = "bot") -> dict[str, Any]:
        response = self.post(f"/v1/admin/organizations/{organization_id}/keys", {"label": label})
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def b2b(self, organization_id: str, **body: Any) -> dict[str, Any]:
        response = self.post(
            "/v1/admin/grants", {"organization_id": organization_id, "key": "b2b", **body}
        )
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]


def bearer(text: str) -> Headers:
    return {"Authorization": f"Bearer {text}"}


def start(make_app: AppFactory, stack: ExitStack, **settings: Any) -> Env:
    provider = ControlledProvider(T0)
    app = make_app(admin_emails=ADMIN_EMAIL, provider=provider, **settings)

    @app.get("/v1/_test/b2b")
    def b2b(access: Access = Depends(require_b2b("test.b2b"))) -> dict[str, Any]:
        return {"limit": access.limit, "via": access.via}

    client = stack.enter_context(TestClient(app))
    admin = admin_headers(client)
    set_flag(client, admin, "entitlement_keys", True)
    return Env(client, provider, admin)


@pytest.fixture
def env(make_app: AppFactory, monkeypatch: pytest.MonkeyPatch) -> Iterator[Env]:
    monkeypatch.setitem(catalog.CATALOG, "test.b2b", B2B)
    monkeypatch.setitem(catalog.CATALOG, "test.user_only", USER_ONLY)
    with ExitStack() as stack:
        yield start(make_app, stack)


def test_organisation_key_paths(env: Env) -> None:
    client = env.client
    active = env.organization("Example Publisher")
    issued = env.key(active)
    env.b2b(active)
    good = bearer(issued["key"])

    read = client.get("/v1/b2b/entitlements", headers=good)
    assert read.status_code == 200, read.text
    assert read.headers["cache-control"] == "no-store"
    body = read.json()
    assert body["organization"] == {"id": active, "name": "Example Publisher"}
    assert body["features"]["test.b2b"] == {"enabled": True, "limit": 500}
    # b2b is never a user tier, and a user tier is never b2b.
    assert body["features"]["test.user_only"] == {"enabled": False, "limit": None}
    assert all(
        v == {"enabled": False, "limit": None}
        for k, v in body["features"].items()
        if k != "test.b2b"
    )
    assert client.get("/v1/_test/b2b", headers=good).json() == {"limit": 500, "via": "b2b"}

    # Every bad key gets the same answer.
    key_id, secret = issued["key"].removeprefix("ovk_").split("_", 1)
    flipped = ("A" if secret[0] != "A" else "B") + secret[1:]
    user = register(client, "person@example.test")["access_token"]
    revoked_org = env.organization("Example Agency")
    revoked = env.key(revoked_org)
    env.b2b(revoked_org)
    assert env.post(f"/v1/admin/organization-keys/{revoked['id']}/revoke").status_code == 200
    bad_keys: list[Headers] = [
        {},
        bearer(f"ovk_{key_id}_{flipped}"),  # wrong secret
        bearer(f"ovk_{'0' * 32}_{secret}"),  # unknown id
        bearer(revoked["key"]),
        bearer(issued["key"] + "x" * 100),  # too long
        bearer(issued["key"][:-1]),  # wrong shape
        bearer(issued["key"].replace("ovk_", "ovx_")),
        bearer(user),  # a user token is not an organisation key
    ]
    answers = set()
    for headers in bad_keys:
        refused = client.get("/v1/b2b/entitlements", headers=headers)
        assert refused.status_code == 401, (headers, refused.text)
        assert refused.headers["www-authenticate"] == "Bearer"
        answers.add(refused.text)
        assert client.get("/v1/_test/b2b", headers=headers).status_code == 401
    assert answers == {
        '{"error":{"code":"invalid_api_key",'
        '"message":"The organisation key is missing or not valid"}}'
    }

    # An organisation key is not a user: user routes answer as for any bad token.
    me = client.get("/v1/me", headers=good)
    assert me.status_code == 401 and me.json()["error"]["code"] == "invalid_token"
    assert (
        client.get("/v1/me/entitlements", headers=good).json()["error"]["code"] == "invalid_token"
    )

    # A valid key without a grant: told what it has (nothing), refused by the routes.
    idle = env.organization("Example Discord Server")
    idle_key = bearer(env.key(idle)["key"])
    assert all(
        not value["enabled"]
        for value in client.get("/v1/b2b/entitlements", headers=idle_key)
        .json()["features"]
        .values()
    )
    refused = client.get("/v1/_test/b2b", headers=idle_key)
    assert refused.status_code == 403
    assert refused.json()["error"] == {
        "code": "b2b_entitlement_required",
        "message": "This organisation does not have access to this feature",
        "details": {"feature": "test.b2b"},
    }
    # premium_gating off is a preview for accounts, never for an organisation.
    set_flag(client, env.admin, "premium_gating", False)
    assert client.get("/v1/_test/b2b", headers=idle_key).status_code == 403
    assert client.get("/v1/_test/b2b", headers=good).status_code == 200

    # Revoking the key or ending the grant stops it at once.
    ending = env.organization("Example Newsletter")
    ending_key = bearer(env.key(ending)["key"])
    env.b2b(ending, ends_at=(T0 + timedelta(hours=1)).isoformat())
    assert client.get("/v1/_test/b2b", headers=ending_key).status_code == 200
    env.provider.current = T0 + timedelta(hours=1)
    assert client.get("/v1/_test/b2b", headers=ending_key).status_code == 403
    assert env.post(f"/v1/admin/organization-keys/{issued['id']}/revoke").status_code == 200
    assert client.get("/v1/_test/b2b", headers=good).status_code == 401

    # Flag off: 404 before any key is looked at.
    set_flag(client, env.admin, "entitlement_keys", False)
    off = client.get("/v1/b2b/entitlements", headers=bearer(revoked["key"]))
    assert off.status_code == 404 and off.json()["error"]["code"] == "feature_disabled"


def test_the_secret_is_shown_once_and_stored_nowhere(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    client = env.client
    organization = env.organization("Example Publisher")
    env.b2b(organization)
    caplog.set_level(logging.DEBUG)
    access = logging.getLogger("oddvex.access")
    level = access.level
    access.addHandler(caplog.handler)
    access.setLevel(logging.INFO)
    try:
        response = env.post(f"/v1/admin/organizations/{organization}/keys", {"label": "bot"})
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        issued = response.json()
        text = issued["key"]
        secret = text.removeprefix(f"ovk_{issued['id']}_")
        assert len(secret) == 43 and secret != text
        assert client.get("/v1/b2b/entitlements", headers=bearer(text)).status_code == 200
    finally:
        access.removeHandler(caplog.handler)
        access.setLevel(level)
    # Both requests' access lines were captured, and neither holds the secret.
    assert len([r for r in caplog.records if r.getMessage() == "request"]) >= 2
    for record in caplog.records:
        assert secret not in record.getMessage()
        assert all(secret not in str(value) for value in vars(record).values())

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        row = db.get(OrganizationKey, issued["id"])
        assert row is not None
        assert row.secret_hash == hashlib.sha256(secret.encode()).hexdigest()
        stored = [str(getattr(row, column.key)) for column in OrganizationKey.__table__.columns]
        assert all(secret not in value for value in stored)
        for entry in db.scalars(select(AuditLog)):
            assert secret not in str(entry.details) and secret not in str(entry.entity_id)
        (audited,) = db.scalars(
            select(AuditLog).where(AuditLog.action == "admin.organization_key_issued")
        )
        assert audited.details == {"organization_id": organization, "label": "bot"}
    # Never shown again.
    listed = client.get("/v1/admin/organizations", headers=env.admin).json()
    assert secret not in str(listed)
    revoked = env.post(f"/v1/admin/organization-keys/{issued['id']}/revoke").json()
    assert "key" not in revoked and secret not in str(revoked)


def test_organisation_and_key_rules(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    client = env.client
    first = env.organization("  Example   Publisher ")
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        row = db.get(Organization, first)
        assert row is not None and row.name == "Example Publisher"
    for name in ("example publisher", "EXAMPLE PUBLISHER", "Example\tPublisher"):
        same = env.post("/v1/admin/organizations", {"name": name})
        assert same.status_code == 409 and same.json()["error"]["code"] == "organization_exists"
    for body in ({"name": "   "}, {"name": ""}, {"name": "x" * 121}, {"name": "A", "extra": 1}):
        assert env.post("/v1/admin/organizations", body).status_code == 422, body
    assert grants.MAX_ORGANIZATIONS == 200
    monkeypatch.setattr(grants, "MAX_ORGANIZATIONS", 2)
    env.organization("Second")
    over = env.post("/v1/admin/organizations", {"name": "Third"})
    assert over.status_code == 409 and over.json()["error"]["code"] == "organization_limit_reached"

    keys = [env.key(first, f"bot {n}") for n in range(grants.MAX_ACTIVE_KEYS)]
    over = env.post(f"/v1/admin/organizations/{first}/keys", {"label": "one more"})
    assert over.status_code == 409 and over.json()["error"]["code"] == "key_limit_reached"
    admin_id = client.get("/v1/me", headers=env.admin).json()["id"]
    assert (keys[0]["created_by"], keys[0]["revoked_by"]) == (admin_id, None)
    for _ in range(2):  # a second revoke changes nothing
        revoked = env.post(f"/v1/admin/organization-keys/{keys[0]['id']}/revoke")
        assert revoked.status_code == 200 and revoked.json()["revoked_at"] is not None
        # Who revoked it is kept on the key, as on a grant, not only in the audit log.
        assert revoked.json()["revoked_by"] == admin_id
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        key_row = db.get(OrganizationKey, keys[0]["id"])
        assert key_row is not None and key_row.revoked_by == admin_id
    assert env.post("/v1/admin/organization-keys/nope/revoke").status_code == 404
    assert env.post(f"/v1/admin/organizations/{'n' * 32}/keys", {"label": "x"}).status_code == 404
    assert env.post(f"/v1/admin/organizations/{first}/keys", {"label": "  "}).status_code == 422
    assert grants.MAX_KEY_ROWS == 50
    monkeypatch.setattr(grants, "MAX_KEY_ROWS", grants.MAX_ACTIVE_KEYS)
    over = env.post(f"/v1/admin/organizations/{first}/keys", {"label": "after a revoke"})
    assert over.status_code == 409 and over.json()["error"]["code"] == "key_limit_reached"

    env.b2b(first)
    listed = client.get("/v1/admin/organizations", headers=env.admin).json()
    assert listed["total"] == 2
    by_id = {o["id"]: o for o in listed["organizations"]}
    assert (by_id[first]["active_keys"], by_id[first]["b2b_active"]) == (4, True)
    assert set(by_id[first]) == {"id", "name", "created_at", "active_keys", "b2b_active"}
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        actions = [a for (a,) in db.execute(select(AuditLog.action))]
    assert actions.count("admin.organization_created") == 2
    assert actions.count("admin.organization_key_issued") == grants.MAX_ACTIVE_KEYS
    assert actions.count("admin.organization_key_revoked") == 1


def test_the_key_route_is_limited_per_address_apart_from_sign_in(
    make_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sign-in routes' number per address and minute (here 3), in a bucket of its own.
    Setting up uses two sign-in requests (register, confirm the address), so a shared
    bucket would refuse the second organisation call; and three organisation calls
    leave the third sign-in request free."""
    monkeypatch.setitem(catalog.CATALOG, "test.b2b", B2B)
    with ExitStack() as stack:
        env = start(make_app, stack, rate_limit_enabled=True, rate_limit_auth_per_minute=3)
        for _ in range(3):
            assert env.client.get("/v1/b2b/entitlements").status_code == 401
        limited = env.client.get("/v1/b2b/entitlements")
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"
        login = env.client.post(
            "/v1/auth/login", json={"email": ADMIN_EMAIL, "password": "correct-horse-battery"}
        )
        assert login.status_code == 200, login.text
