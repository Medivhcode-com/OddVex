"""Feature flags, the require_flag dependency, plans and entitlements."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from oddvex_api.alerts.schemas import MAX_ACTIVE_ALERTS
from oddvex_api.db import FeatureFlag
from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature
from oddvex_api.entitlements.service import (
    Access,
    Entitlements,
    require_entitlement,
    resolve,
)
from oddvex_api.flags import service as flags
from oddvex_api.flags.catalog import KNOWN_FLAGS
from oddvex_api.flags.service import require_flag

from .conftest import admin_headers, auth_headers, set_flag

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)

DEFAULTS = {
    "community": False,
    "community_leaderboard": False,
    "value_screen": True,
    "tracker_analytics": True,
    "email_flows": True,
    "premium_gating": False,
    "snapshot_archive": False,
    "calculation_provenance": False,
    "entitlement_keys": False,
    "profile_settings": False,
    "data_feeds": False,
    "suppression_hook": False,
    "check_my_bet": False,
    "sync_inbox": False,
    "leak_report": False,
    "today": False,
    "records_pack": False,
    "tax_estimate": False,
    "dollar_view": False,
    "tap_to_explain": False,
    "clear_mode": False,
    "consensus_stress": False,
    "trend_stress": False,
    "quiet_mode": False,
    "open_scorecards": False,
    "market_search": False,
    "onboarding": False,
    "bet_tags": False,
}


# ---------------------------------------------------------------------- flags
def test_known_flags_and_their_safe_defaults() -> None:
    assert {key: spec.default for key, spec in KNOWN_FLAGS.items()} == DEFAULTS
    assert all(spec.description for spec in KNOWN_FLAGS.values())


def test_list_flags_is_public_and_returns_the_defaults(client: TestClient) -> None:
    response = client.get("/v1/flags")
    assert response.status_code == 200
    assert response.json() == {"flags": DEFAULTS}


def test_a_database_row_overrides_the_default(app: FastAPI, client: TestClient) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, "community", True)
        flags.set_flag(db, "value_screen", False)
        # A row for a key the code does not know is ignored.
        db.add(FeatureFlag(key="mystery", description="", enabled=True))
        db.commit()
        assert flags.is_enabled(db, "community") is True
        assert flags.is_enabled(db, "email_flows") is True
    assert client.get("/v1/flags").json() == {
        "flags": {**DEFAULTS, "community": True, "value_screen": False}
    }


def test_set_flag_reports_the_previous_effective_state(app: FastAPI, client: TestClient) -> None:
    with app.state.session_factory() as db:
        before, row = flags.set_flag(db, "community", True)
        assert before is False and row.enabled is True
        db.commit()
        before, row = flags.set_flag(db, "community", False)
        assert before is True and row.enabled is False
        with pytest.raises(KeyError):
            flags.set_flag(db, "nope", True)


def test_require_flag_returns_404_feature_disabled_when_off(app: FastAPI) -> None:
    @app.get("/v1/_test/community", dependencies=[Depends(require_flag("community"))])
    def community() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as client:
        off = client.get("/v1/_test/community")
        assert off.status_code == 404
        assert off.json() == {
            "error": {
                "code": "feature_disabled",
                "message": "This feature is not available",
                "details": {"flag": "community"},
            }
        }
        with app.state.session_factory() as db:
            flags.set_flag(db, "community", True)
            db.commit()
        assert client.get("/v1/_test/community").json() == {"ok": True}


def test_require_flag_rejects_an_unknown_key() -> None:
    with pytest.raises(KeyError):
        require_flag("not_a_flag")


def test_flagged_routes_are_gone_while_their_flag_is_off(admin_client: TestClient) -> None:
    admin = admin_headers(admin_client)
    user = auth_headers(admin_client)
    assert admin_client.get("/v1/value").status_code == 200
    assert admin_client.get("/v1/bets/analytics", headers=user).status_code == 200
    for key in ("value_screen", "tracker_analytics", "email_flows"):
        set_flag(admin_client, admin, key, False)
    calls = [
        ("GET", "/v1/value", None, None),
        ("GET", "/v1/bets/analytics", None, user),
        ("POST", "/v1/search/markets", {"q": "Evander Tidewell points"}, None),
        ("POST", "/v1/auth/verify-email/request", None, user),
        ("POST", "/v1/auth/verify-email/confirm", {"token": "x" * 43}, None),
        ("POST", "/v1/auth/password-reset/request", {"email": "ada@example.test"}, None),
        (
            "POST",
            "/v1/auth/password-reset/confirm",
            {"token": "x" * 43, "new_password": "another-password-1"},
            None,
        ),
    ]
    for method, path, body, headers in calls:
        response = admin_client.request(method, path, json=body, headers=headers)
        assert response.status_code == 404, (path, response.text)
        assert response.json()["error"]["code"] == "feature_disabled", path
    # Everything else keeps working, and switching a flag back on restores the route.
    assert admin_client.get("/v1/bets/summary", headers=user).status_code == 200
    set_flag(admin_client, admin, "value_screen", True)
    assert admin_client.get("/v1/value").status_code == 200


# --------------------------------------------------------------- entitlements
def test_entitlements_require_authentication(client: TestClient) -> None:
    response = client.get("/v1/me/entitlements")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_entitlements_are_a_preview_while_gating_is_off(
    client: TestClient, headers: dict[str, str]
) -> None:
    me = client.get("/v1/me", headers=headers).json()
    assert me["plan"] == "free"
    body = client.get("/v1/me/entitlements", headers=headers).json()
    assert body == {
        "plan": "free",
        "preview": True,
        "features": {
            "alerts.max_active": {"enabled": True, "limit": MAX_ACTIVE_ALERTS},
            "value_screen": {"enabled": True, "limit": None},
            "tracker_analytics": {"enabled": True, "limit": None},
            "odds_history_hours": {"enabled": True, "limit": 48},
            # F01: the free cap is counted only while gating is on; the preview is unlimited.
            "check_my_bet.checks_per_day": {"enabled": True, "limit": None},
            "sync_inbox": {"enabled": True, "limit": None},
            # F03: the preview gives every account the most generous column (D-019).
            "leak_report": {"enabled": True, "limit": None},
            "leak_report.breakdown": {"enabled": True, "limit": None},
            "leak_report.history": {"enabled": True, "limit": 52},
            "today.live_refresh": {"enabled": True, "limit": None},
            "records_pack": {"enabled": True, "limit": None},
            "dollar_view": {"enabled": True, "limit": None},
            "tap_to_explain": {"enabled": True, "limit": None},
            "clear_mode": {"enabled": True, "limit": None},
            "consensus_stress": {"enabled": True, "limit": None},
            "trend_stress": {"enabled": True, "limit": None},
            "scorecards": {"enabled": True, "limit": None},
            "market_search": {"enabled": True, "limit": None},
            "onboarding": {"enabled": True, "limit": None},
            "bet_tags": {"enabled": True, "limit": None},
            "bet_tags.rules": {"enabled": True, "limit": None},
            "bet_tags.results": {"enabled": True, "limit": None},
        },
    }


#: Features whose tiers a backlog item decided ("Tier:" line), with the item. Each gives a
#: free user a daily allowance, never a feature switched off; premium and pro are unlimited.
GATED = {"check_my_bet.checks_per_day": "F01"}

#: Features the catalog makes premium-only, each from its backlog item's Tier line (built
#: under D-019; listed for the Founder in the item's feature document). Written out here,
#: so that making another feature premium-only is a visible change to this test.
PREMIUM_ONLY = {
    "leak_report.breakdown": "F03, Tier: free headline, premium breakdown and history",
    "today.live_refresh": "F04, Tier: free, premium live refresh",
    "records_pack": "F05, Tier: premium, plus a one-time unlock",
    # F15 bet tags: rules and results by tag are Premium and Pro (OQ-120).
    "bet_tags.rules": "F15, Tier: three tags free; bulk rules and scorecards premium",
    "bet_tags.results": "F15, Tier: three tags free; bulk rules and scorecards premium",
}


def test_the_shipped_catalog_gates_nothing(admin_client: TestClient) -> None:
    """No packaging decision has been made beyond five backlog items' placeholders: every
    other feature gives each user tier the same thing, so even with the flag on every other
    feature stays enabled for a free user. The exceptions, listed here so any other tiered
    entry still fails: ``GATED``, F01 Check My Bet's free daily cap of checks (OQ-50), and
    ``tiered``, with their exact specs: the F03 Leak Report's premium breakdown and history
    (OQ-60), F04 Today's premium live refresh (OQ-68), F05's records pack, Premium and
    Pro or the one-time unlock ``records_unlock`` (OQ-71), and F15's bet tags, 3 tags on
    Free and bulk rules and results by tag on Premium and Pro (OQ-01, OQ-120).
    ``PREMIUM_ONLY`` names the tiered entries a free user does not get at all (the F03
    breakdown, the F04 live refresh, the F05 records pack and F15's rules and results).
    All are placeholders shipped under the Founder's build-session waiver (D-019, O-17
    open)."""
    tiered = {
        "leak_report.breakdown": catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
        "leak_report.history": catalog.Feature(
            free=catalog.Entitlement(True, 2),
            premium=catalog.Entitlement(True, 52),
            pro=catalog.Entitlement(True, 52),
        ),
        "today.live_refresh": catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
        "records_pack": catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
            unlocked_by="records_unlock",
        ),
        "bet_tags": catalog.Feature(
            free=catalog.Entitlement(True, 3),
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
        "bet_tags.rules": catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
        "bet_tags.results": catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
    }
    for feature, spec in catalog.CATALOG.items():
        if feature in GATED:
            assert spec.free.enabled and spec.free.limit is not None, feature
            assert spec.premium == spec.pro and spec.premium.limit is None, feature
            continue
        if feature in tiered:
            assert spec == tiered[feature], feature
            if feature in PREMIUM_ONLY:
                assert not spec.free.enabled and spec.premium.enabled and spec.pro.enabled, feature
            continue
        assert spec.free == spec.premium == spec.pro and spec.free.enabled, feature
    assert set(PREMIUM_ONLY) <= set(tiered) <= set(catalog.CATALOG)
    admin = admin_headers(admin_client)
    user = auth_headers(admin_client)
    set_flag(admin_client, admin, "premium_gating", True)
    body = admin_client.get("/v1/me/entitlements", headers=user).json()
    assert body["preview"] is False and body["plan"] == "free"
    assert body["features"]["leak_report.breakdown"]["enabled"] is False
    assert body["features"]["leak_report.history"] == {"enabled": True, "limit": 2}
    assert all(feature["enabled"] for key, feature in body["features"].items() if key not in tiered)
    assert {key for key, feature in body["features"].items() if not feature["enabled"]} == set(
        PREMIUM_ONLY
    )
    assert body["features"]["bet_tags"] == {"enabled": True, "limit": 3}
    assert body["features"]["bet_tags.rules"]["enabled"] is False
    assert body["features"]["bet_tags.results"]["enabled"] is False
    assert admin_client.get("/v1/value").status_code == 200
    assert admin_client.get("/v1/bets/analytics", headers=user).status_code == 200


def _generosity(entitlement: Entitlement) -> tuple[int, float]:
    if not entitlement.enabled:
        return (0, 0)
    return (1, float("inf") if entitlement.limit is None else entitlement.limit)


def test_each_tier_is_at_least_as_generous_as_the_one_before() -> None:
    """Premium includes at least what free does, and Pro at least what Premium does,
    for every shipped feature. The resolver never infers this (no tier is implied by
    another), so a feature added with a forgotten or smaller pro column fails here.
    Whether Pro must include all of Premium is OQ-30; change this test if the Founder
    decides otherwise."""
    for feature, spec in catalog.CATALOG.items():
        assert _generosity(spec.free) <= _generosity(spec.premium), feature
        assert _generosity(spec.premium) <= _generosity(spec.pro), feature


def test_there_is_no_purchase_or_billing_route(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for path in paths:
        for word in ("purchase", "checkout", "billing", "subscribe", "payment", "upgrade"):
            assert word not in path, path
    plan_writers = [
        (method, path)
        for path, item in paths.items()
        for method in item
        if "plan" in path and method != "get"
    ]
    assert plan_writers == [("put", "/v1/admin/users/{user_id}/plan")]


@pytest.fixture
def premium_only(monkeypatch: pytest.MonkeyPatch) -> str:
    """A premium-only feature that exists for these tests only."""
    monkeypatch.setitem(
        catalog.CATALOG,
        "test.premium_only",
        Feature(free=NOT_INCLUDED, premium=Entitlement(True, 7), pro=Entitlement(True, 7)),
    )
    return "test.premium_only"


def test_entitlement_resolution(premium_only: str) -> None:
    spec = catalog.CATALOG[premium_only]

    def answer(plan: str, gating: bool) -> Entitlement:
        return resolve(spec, plan=plan, now=NOW, gating=gating, keys_on=False).entitlement

    assert answer("free", gating=False) == Entitlement(True, 7)
    assert answer("free", gating=True) == Entitlement(False)
    assert answer("premium", gating=True) == Entitlement(True, 7)
    # An unknown plan value is treated as free, never as more.
    assert answer("gold", gating=True) == Entitlement(False)


def test_require_entitlement_with_gating_on(
    make_app,
    premium_only: str,  # type: ignore[no-untyped-def]
) -> None:
    app = make_app(admin_emails="boss@example.test")

    @app.get("/v1/_test/premium")
    def premium(
        granted: Access = Depends(require_entitlement(premium_only)),
    ) -> dict[str, int | None]:
        return {"limit": granted.limit}

    with TestClient(app) as client:
        admin = admin_headers(client)
        user = auth_headers(client)
        user_id = client.get("/v1/me", headers=user).json()["id"]
        assert client.get("/v1/_test/premium").status_code == 401

        # Gating off (the default): a free user is let through.
        assert client.get("/v1/_test/premium", headers=user).json() == {"limit": 7}
        preview = client.get("/v1/me/entitlements", headers=user).json()
        assert preview["preview"] is True
        assert preview["features"][premium_only] == {"enabled": True, "limit": 7}

        set_flag(client, admin, "premium_gating", True)
        denied = client.get("/v1/_test/premium", headers=user)
        assert denied.status_code == 403  # not 402: nothing can be paid for
        assert denied.json() == {
            "error": {
                "code": "plan_required",
                "message": "Your plan does not include this feature",
                "details": {
                    "feature": premium_only,
                    "plan": "free",
                    "required_plan": "premium",
                },
            }
        }
        gated = client.get("/v1/me/entitlements", headers=user).json()
        assert gated["preview"] is False
        assert gated["features"][premium_only] == {"enabled": False, "limit": None}

        # Only an administrator can grant the plan.
        granted = client.put(
            f"/v1/admin/users/{user_id}/plan", json={"plan": "premium"}, headers=admin
        )
        assert granted.status_code == 200 and granted.json()["plan"] == "premium"
        assert client.get("/v1/_test/premium", headers=user).json() == {"limit": 7}
        after = client.get("/v1/me/entitlements", headers=user).json()
        assert after["plan"] == "premium"
        assert after["features"][premium_only] == {"enabled": True, "limit": 7}
        assert client.get("/v1/me", headers=user).json()["plan"] == "premium"

        set_flag(client, admin, "premium_gating", False)
        assert client.get("/v1/me/entitlements", headers=user).json()["preview"] is True


def test_check_entitlement_rejects_an_unknown_feature() -> None:
    ent = Entitlements(plan="free", now=NOW, gating=True, keys_on=False)
    with pytest.raises(KeyError):
        ent.check("not.a.feature")
