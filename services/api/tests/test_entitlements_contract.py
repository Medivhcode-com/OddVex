"""P0.3, the "Done when" line: one helper answers "may this user use feature X" for
API, web and mobile.

This is the API third of it. The same hand-written table
(``data/fixtures/entitlements/contract.json``) is read by the web and mobile tests
(``apps/web/src/lib/may-use.test.ts``, ``apps/mobile/src/api/entitlements.test.ts``),
which put the bodies recorded here (``responses.json``) through the client helper. So
for every account, feature and league there is one expected answer, and the route
behind the helper, the document the clients read and both client helpers must give it.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.organizations import require_b2b
from oddvex_api.entitlements.service import Access, EntitlementsDep, require_entitlement

from .conftest import AppFactory
from .entitlements_support import (
    CONTRACT,
    RESPONSES_PATH,
    World,
    build_world,
    expected_rows,
    install_fx_catalog,
)

MODES = ("enforced", "preview")


def _answer(access: Access) -> dict[str, Any]:
    return {"enabled": access.enabled, "limit": access.limit, "via": access.via}


def _require_route(key: str, per_league: bool) -> Callable[..., dict[str, Any]]:
    if per_league:

        def by_league(ent: EntitlementsDep, league: str | None = None) -> dict[str, Any]:
            return _answer(ent.require(key, league=league))

        return by_league

    def account_wide(access: Access = Depends(require_entitlement(key))) -> dict[str, Any]:
        return _answer(access)

    return account_wide


def _check_route(key: str) -> Callable[..., dict[str, Any]]:
    def check(ent: EntitlementsDep, league: str | None = None) -> dict[str, Any]:
        return _answer(ent.check(key, league=league))

    return check


def _b2b_route(key: str) -> Callable[..., dict[str, Any]]:
    def b2b(access: Access = Depends(require_b2b(key))) -> dict[str, Any]:
        return _answer(access)

    return b2b


def mount_fx_routes(app: FastAPI) -> None:
    """One route per feature behind each form of the helper."""
    for key, spec in catalog.CATALOG.items():
        slug = key.removeprefix("fx.")
        app.get(f"/v1/_fx/require/{slug}")(_require_route(key, spec.per_league))
        app.get(f"/v1/_fx/check/{slug}")(_check_route(key))
        app.get(f"/v1/_fx/b2b/{slug}")(_b2b_route(key))


@pytest.fixture
def world(make_app: AppFactory, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    install_fx_catalog(monkeypatch)
    with ExitStack() as stack:

        def client_factory(app: FastAPI) -> TestClient:
            mount_fx_routes(app)
            return stack.enter_context(TestClient(app))

        yield build_world(make_app, client_factory)


def _document_answer(document: dict[str, Any], feature: str, league: str) -> dict[str, Any]:
    entry = document["features"][feature]
    return entry.get("by_league", {}).get(league, entry)  # type: ignore[no-any-return]


def test_the_fixture_table_has_both_answers_for_every_feature() -> None:
    """A helper that always says yes, or always no, cannot pass the tests below."""
    seen: dict[str, set[bool]] = {key: set() for key in CONTRACT["features"]}
    for principal in CONTRACT["expected"]["enforced"]:
        for feature, _league, enabled, _limit in expected_rows("enforced", principal):
            seen[feature].add(enabled)
    for organization in CONTRACT["expected"]["organizations"].values():
        if isinstance(organization, dict):
            for feature, (enabled, _limit) in organization.get("features", {}).items():
                seen[feature].add(enabled)
    assert all(answers == {True, False} for answers in seen.values()), seen
    # Signed-in accounts differ by plan, by grant, by league and by the clock.
    table = CONTRACT["expected"]["enforced"]
    assert table["free"] != table["premium_plan"] != table["pro_grant"] != table["free"]
    assert isinstance(table["nfl_pass"]["fx.league_premium"], dict)
    assert table["expired_pass"] == table["future_pass"] == table["revoked_pro"] == table["free"]


FEATURE_DOC = Path(__file__).resolve().parents[3] / "docs" / "features" / "p0-3.md"


def test_the_feature_document_counts_the_fixture_right() -> None:
    """``docs/features/p0-3.md`` describes this table to later items: each count it gives
    must be the table's, and must match the list it gives beside the count."""
    text = " ".join(FEATURE_DOC.read_text(encoding="utf-8").split())
    leagues = len(CONTRACT["leagues"])
    for noun, expected, separator in (
        ("principals", len(CONTRACT["principals"]), ";"),
        ("organisations", len(CONTRACT["organizations"]), ";"),
        ("test-only features", len(CONTRACT["features"]), ";"),
        ("leagues", leagues, ","),
    ):
        found = re.search(rf"(\d+) {noun} \(([^)]*)\)", text)
        assert found is not None, noun
        assert int(found.group(1)) == expected, (noun, found.group(1), expected)
        assert len(found.group(2).split(separator)) == expected, (noun, found.group(2))


def test_one_helper_gives_every_fixture_answer_on_the_api(world: World) -> None:
    client = world.client
    checked = 0
    for mode in MODES:
        world.gating(mode == "enforced")
        for principal in CONTRACT["expected"][mode]:
            headers = world.users.get(principal)
            signed_in = headers is not None
            document = None
            if signed_in:
                read = client.get("/v1/me/entitlements", headers=headers)
                assert read.status_code == 200, read.text
                document = read.json()
                assert document["preview"] is (mode == "preview")
            else:
                assert client.get("/v1/me/entitlements").status_code == 401
            for feature, league, enabled, limit in expected_rows(mode, principal):
                where = (mode, principal, feature, league)
                slug = feature.removeprefix("fx.")
                params = {"league": league} if league else {}
                # The route behind the helper. It needs an account: a visitor is
                # refused with 401 even where the free column is enabled, which is the
                # answer mayUse gives a visitor (no document) on web and mobile.
                required = client.get(f"/v1/_fx/require/{slug}", params=params, headers=headers)
                if not signed_in:
                    assert required.status_code == 401, (where, required.text)
                    assert required.json()["error"]["code"] == "not_authenticated", where
                elif enabled:
                    assert required.status_code == 200, (where, required.text)
                    assert required.json()["enabled"] is True, where
                    assert required.json()["limit"] == limit, where
                else:
                    assert required.status_code == 403, (where, required.text)
                    assert required.json()["error"]["code"] == "plan_required", where
                    assert required.json()["error"]["details"]["feature"] == feature
                # The same question asked as a value.
                asked = client.get(f"/v1/_fx/check/{slug}", params=params, headers=headers)
                assert asked.status_code == 200, (where, asked.text)
                assert asked.json()["enabled"] is enabled, where
                assert asked.json()["limit"] == (limit if enabled else 0), where
                # The document web and mobile read.
                if document is not None:
                    answer = _document_answer(document, feature, league)
                    assert answer["enabled"] is enabled, where
                    assert answer["limit"] == limit, where
                checked += 1
    assert checked == (11 + 5) * 6 * 3

    # Organisations: the same answers whatever premium_gating says.
    for mode in MODES:
        world.gating(mode == "enforced")
        for name, expected in CONTRACT["expected"]["organizations"].items():
            if name == "how_to_read":
                continue
            key = {"Authorization": f"Bearer {world.organization_keys[name]}"}
            read = client.get("/v1/b2b/entitlements", headers=key)
            assert read.status_code == expected["status"], (name, read.text)
            if expected["status"] != 200:
                assert read.json()["error"]["code"] == "invalid_api_key", name
                for feature in CONTRACT["features"]:
                    refused = client.get(f"/v1/_fx/b2b/{feature.removeprefix('fx.')}", headers=key)
                    assert refused.status_code == 401, (name, feature)
                continue
            assert read.json()["organization"]["name"] == CONTRACT["organizations"][name]["name"]
            for feature, (enabled, limit) in expected["features"].items():
                where = (mode, name, feature)
                assert read.json()["features"][feature] == {"enabled": enabled, "limit": limit}
                route = client.get(f"/v1/_fx/b2b/{feature.removeprefix('fx.')}", headers=key)
                if enabled:
                    assert route.status_code == 200, (where, route.text)
                    assert route.json() == {"enabled": True, "limit": limit, "via": "b2b"}
                else:
                    assert route.status_code == 403, (where, route.text)
                    assert route.json()["error"]["code"] == "b2b_entitlement_required"
                # An organisation key is never a user, and a user never an organisation.
                as_user = client.get(f"/v1/_fx/require/{feature.removeprefix('fx.')}", headers=key)
                assert as_user.status_code == 401, where
                assert as_user.json()["error"]["code"] == "invalid_token", where


def test_the_recorded_responses_are_what_the_api_says(world: World) -> None:
    """``responses.json`` is what the web and mobile tests feed their helper. It is
    compared whole with the live answers here, so the clients are tested against what
    the server really sends. ``ODDVEX_UPDATE_FIXTURES=1`` rewrites it."""
    live: dict[str, dict[str, Any]] = {}
    for mode in MODES:
        world.gating(mode == "enforced")
        live[mode] = {}
        for principal in CONTRACT["expected"][mode]:
            if principal not in world.users:
                continue
            body = world.client.get("/v1/me/entitlements", headers=world.users[principal]).json()
            # Only the fixture's features: nothing a later item adds to the shipped
            # catalog can change this file.
            assert body["features"] and all(key.startswith("fx.") for key in body["features"])
            live[mode][principal] = body
    if os.environ.get("ODDVEX_UPDATE_FIXTURES") == "1":
        RESPONSES_PATH.write_text(json.dumps(live, indent=2) + "\n", encoding="utf-8")
    recorded = json.loads(RESPONSES_PATH.read_text(encoding="utf-8"))
    assert recorded == live
