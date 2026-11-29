"""Shared by the entitlement tests: the contract fixture, its test-only catalog and the
accounts and organisations it describes, built through the real routes."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature

from .conftest import AppFactory, admin_headers, register, set_flag
from .fakes import ControlledProvider

FIXTURES = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "entitlements"
CONTRACT_PATH = FIXTURES / "contract.json"
RESPONSES_PATH = FIXTURES / "responses.json"
CONTRACT: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(CONTRACT["now"])
SETUP_AT = datetime.fromisoformat(CONTRACT["setup_at"])
LEAGUES: list[str] = CONTRACT["leagues"]

Headers = dict[str, str]


def _entitlement(raw: dict[str, Any] | None) -> Entitlement:
    return NOT_INCLUDED if raw is None else Entitlement(raw["enabled"], raw["limit"])


def fx_catalog() -> dict[str, Feature]:
    """The fixture's test-only features as a catalog."""
    return {
        key: Feature(
            free=_entitlement(raw["free"]),
            premium=_entitlement(raw["premium"]),
            pro=_entitlement(raw["pro"]),
            b2b=_entitlement(raw.get("b2b")),
            per_league=raw.get("per_league", False),
        )
        for key, raw in CONTRACT["features"].items()
    }


def install_fx_catalog(monkeypatch: pytest.MonkeyPatch) -> dict[str, Feature]:
    """Replace the catalog whole, so nothing a later item adds to the shipped catalog
    can change what these tests see or record."""
    features = fx_catalog()
    monkeypatch.setattr(catalog, "CATALOG", features)
    return features


def expected_rows(mode: str, principal: str) -> list[tuple[str, str, bool, int | None]]:
    """``(feature, league, enabled, limit)`` for every league of every feature."""
    rows = []
    for feature, value in CONTRACT["expected"][mode][principal].items():
        for league in LEAGUES:
            enabled, limit = value[league] if isinstance(value, dict) else value
            rows.append((feature, league, enabled, limit))
    return rows


@dataclass
class World:
    """One app with the fixture's accounts and organisations in it, at ``NOW``."""

    app: FastAPI
    client: TestClient
    provider: ControlledProvider
    admin: Headers
    users: dict[str, Headers] = field(default_factory=dict)
    user_ids: dict[str, str] = field(default_factory=dict)
    organizations: dict[str, str] = field(default_factory=dict)
    organization_keys: dict[str, str] = field(default_factory=dict)

    def gating(self, on: bool) -> None:
        set_flag(self.client, self.admin, "premium_gating", on)


def create_grant(client: TestClient, admin: Headers, **body: Any) -> dict[str, Any]:
    response = client.post("/v1/admin/grants", json=body, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _grant(
    client: TestClient, admin: Headers, holder: dict[str, str], spec: dict[str, Any]
) -> None:
    body = {k: v for k, v in spec.items() if k != "revoked"}
    grant = create_grant(client, admin, **holder, **body)
    if spec.get("revoked"):
        revoked = client.post(f"/v1/admin/grants/{grant['id']}/revoke", headers=admin)
        assert revoked.status_code == 200, revoked.text


def build_world(
    make_app: AppFactory,
    client_factory: Any,
    principals: list[str] | None = None,
    organizations: list[str] | None = None,
) -> World:
    """Create the fixture's accounts and organisations through the real routes with the
    clock at ``SETUP_AT``, then move the clock to ``NOW``. ``entitlement_keys`` is on and
    ``premium_gating`` is off when this returns."""
    provider = ControlledProvider(SETUP_AT)
    app = make_app(admin_emails="boss@example.test", provider=provider)
    client: TestClient = client_factory(app)
    admin = admin_headers(client)
    set_flag(client, admin, "entitlement_keys", True)
    world = World(app=app, client=client, provider=provider, admin=admin)
    names = list(CONTRACT["principals"]) if principals is None else principals
    for name in names:
        spec = CONTRACT["principals"][name]
        if spec.get("signed_in") is False:
            continue
        account = register(client, f"{name.replace('_', '-')}@example.test")
        user_id = account["user"]["id"]
        world.users[name] = {"Authorization": f"Bearer {account['access_token']}"}
        world.user_ids[name] = user_id
        if spec["plan"] != "free":
            changed = client.put(
                f"/v1/admin/users/{user_id}/plan", json={"plan": spec["plan"]}, headers=admin
            )
            assert changed.status_code == 200, changed.text
        for grant in spec["grants"]:
            _grant(client, admin, {"user_id": user_id}, grant)
    for name in list(CONTRACT["organizations"]) if organizations is None else organizations:
        spec = CONTRACT["organizations"][name]
        created = client.post("/v1/admin/organizations", json={"name": spec["name"]}, headers=admin)
        assert created.status_code == 201, created.text
        organization_id = created.json()["id"]
        world.organizations[name] = organization_id
        issued = client.post(
            f"/v1/admin/organizations/{organization_id}/keys",
            json={"label": "contract"},
            headers=admin,
        )
        assert issued.status_code == 201, issued.text
        world.organization_keys[name] = issued.json()["key"]
        if spec["key"] == "revoked":
            revoked = client.post(
                f"/v1/admin/organization-keys/{issued.json()['id']}/revoke", headers=admin
            )
            assert revoked.status_code == 200, revoked.text
        for grant in spec["grants"]:
            _grant(client, admin, {"organization_id": organization_id}, grant)
    provider.current = NOW
    return world
