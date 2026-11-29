"""P0.3: how free, premium, pro and pass resolve, the entitlement_keys flag, the
administrator routes for grants, and the rules that make the helper hard to misuse.

The "Done when" line itself is ``test_entitlements_contract.py``; the organisation (b2b)
key is ``test_entitlements_b2b.py``; "nothing outside the package decides from a plan" is
``test_entitlements_single_place.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import AuditLog, EntitlementGrant, User
from oddvex_api.entitlements import catalog, grants
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature
from oddvex_api.entitlements.organizations import OrganizationEntitlements, require_b2b
from oddvex_api.entitlements.service import (
    MAX_LIVE_GRANTS,
    Access,
    Entitlements,
    EntitlementsDep,
    GrantFacts,
    allowance_reached,
    entitlements_of,
    require_entitlement,
    resolve,
    resolve_b2b,
)
from oddvex_api.errors import ApiError

from .conftest import ADMIN_EMAIL, AppFactory, admin_headers, register, set_flag
from .fakes import ControlledProvider
from .test_audit_auth_admin_data_rights import rows_of_user

T0 = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
Headers = dict[str, str]

ON = Entitlement(True)
PREMIUM = Feature(free=NOT_INCLUDED, premium=ON, pro=ON)
PRO = Feature(free=NOT_INCLUDED, premium=NOT_INCLUDED, pro=ON)
LEAGUE = Feature(free=NOT_INCLUDED, premium=ON, pro=ON, per_league=True)
#: A larger number beats a smaller one, and the highest tier does not win by rank.
TIERED = Feature(free=Entitlement(True, 3), premium=Entitlement(True, 10), pro=Entitlement(True, 5))
B2B = Feature(free=NOT_INCLUDED, premium=NOT_INCLUDED, pro=NOT_INCLUDED, b2b=Entitlement(True, 500))
TEST_FEATURES = {
    "test.premium": PREMIUM,
    "test.pro_only": PRO,
    "test.league": LEAGUE,
    "test.tiered": TIERED,
    "test.b2b": B2B,
}


def grant(key: str, **fields: Any) -> GrantFacts:
    values: dict[str, Any] = {"league": None, "starts_at": T0 - timedelta(days=1), "ends_at": None}
    values.update(fields)
    return GrantFacts(key=key, **values)


END = T0 + timedelta(days=30)
NFL_PASS = grant("pass", league="nfl", ends_at=END)


# ------------------------------------------------------------- the resolver
#: (case, feature, plan, grants, gating, keys_on, league) -> (enabled, limit, via)
RESOLVE_TABLE: list[
    tuple[str, Feature, str | None, list[GrantFacts], bool, bool, str | None, Any]
] = [
    # Visitors: the free column, whatever the flags say.
    ("visitor, enforced", PREMIUM, None, [], True, True, None, (False, None, None)),
    ("visitor, preview", PREMIUM, None, [], False, True, None, (False, None, None)),
    ("visitor gets free's number", TIERED, None, [], False, True, None, (True, 3, "free")),
    # Preview: the most generous user tier, for every signed-in account.
    ("preview, free plan", PRO, "free", [], False, False, None, (True, None, "preview")),
    (
        "preview takes the largest number",
        TIERED,
        "free",
        [],
        False,
        False,
        None,
        (True, 10, "preview"),
    ),
    ("preview never gives b2b", B2B, "premium", [], False, True, None, (False, None, None)),
    # Plans.
    ("free plan", PREMIUM, "free", [], True, True, None, (False, None, None)),
    ("free plan, its number", TIERED, "free", [], True, True, None, (True, 3, "free")),
    ("premium plan", PREMIUM, "premium", [], True, True, None, (True, None, "premium")),
    ("premium plan is not pro", PRO, "premium", [], True, True, None, (False, None, None)),
    ("unknown plan value", PREMIUM, "gold", [], True, True, None, (False, None, None)),
    ("'pro' is not a plan value", PRO, "pro", [], True, True, None, (False, None, None)),
    # Grants count only while entitlement_keys is on.
    ("pro grant, keys off", PRO, "free", [grant("pro")], True, False, None, (False, None, None)),
    ("pro grant", PRO, "free", [grant("pro")], True, True, None, (True, None, "pro")),
    (
        "premium grant",
        PREMIUM,
        "free",
        [grant("premium")],
        True,
        True,
        None,
        (True, None, "premium"),
    ),
    ("unknown grant key", PREMIUM, "free", [grant("gold")], True, True, None, (False, None, None)),
    ("b2b row on an account", B2B, "free", [grant("b2b")], True, True, None, (False, None, None)),
    (
        "b2b row gives a user nothing",
        PREMIUM,
        "free",
        [grant("b2b")],
        True,
        True,
        None,
        (False, None, None),
    ),
    (
        "premium row with a league",
        PREMIUM,
        "free",
        [grant("premium", league="nfl")],
        True,
        True,
        "nfl",
        (False, None, None),
    ),
    (
        "pro row with a league",
        PRO,
        "free",
        [grant("pro", league="nfl")],
        True,
        True,
        None,
        (False, None, None),
    ),
    # Dates: the start is inclusive, the end exclusive.
    (
        "revoked",
        PRO,
        "free",
        [grant("pro", revoked_at=T0 - SECOND)],
        True,
        True,
        None,
        (False, None, None),
    ),
    (
        "starts in a second",
        PRO,
        "free",
        [grant("pro", starts_at=T0 + SECOND)],
        True,
        True,
        None,
        (False, None, None),
    ),
    (
        "starts now",
        PRO,
        "free",
        [grant("pro", starts_at=T0)],
        True,
        True,
        None,
        (True, None, "pro"),
    ),
    ("ends now", PRO, "free", [grant("pro", ends_at=T0)], True, True, None, (False, None, None)),
    (
        "ends in a second",
        PRO,
        "free",
        [grant("pro", ends_at=T0 + SECOND)],
        True,
        True,
        None,
        (True, None, "pro"),
    ),
    # A pass: the premium column, for a per-league feature, in its league only.
    ("pass, its league", LEAGUE, "free", [NFL_PASS], True, True, "nfl", (True, None, "pass")),
    ("pass, another league", LEAGUE, "free", [NFL_PASS], True, True, "nba", (False, None, None)),
    ("pass, no league asked", LEAGUE, "free", [NFL_PASS], True, True, None, (False, None, None)),
    (
        "pass on an account-wide feature",
        PREMIUM,
        "free",
        [NFL_PASS],
        True,
        True,
        "nfl",
        (False, None, None),
    ),
    ("pass never gives pro", PRO, "free", [NFL_PASS], True, True, "nfl", (False, None, None)),
    (
        "pass with no league",
        LEAGUE,
        "free",
        [grant("pass", ends_at=END)],
        True,
        True,
        None,
        (False, None, None),
    ),
    (
        "pass with no end",
        LEAGUE,
        "free",
        [grant("pass", league="nfl")],
        True,
        True,
        "nfl",
        (False, None, None),
    ),
    ("pass, keys off", LEAGUE, "free", [NFL_PASS], True, False, "nfl", (False, None, None)),
    (
        "premium plan and a pass",
        LEAGUE,
        "premium",
        [NFL_PASS],
        True,
        True,
        "nba",
        (True, None, "premium"),
    ),
    # More than one: the most generous allowance, whatever the order.
    (
        "premium and pro",
        TIERED,
        "free",
        [grant("pro"), grant("premium")],
        True,
        True,
        None,
        (True, 10, "premium"),
    ),
    (
        "pro and premium",
        TIERED,
        "free",
        [grant("premium"), grant("pro")],
        True,
        True,
        None,
        (True, 10, "premium"),
    ),
    (
        "pro alone, its own number",
        TIERED,
        "free",
        [grant("pro")],
        True,
        True,
        None,
        (True, 5, "pro"),
    ),
    ("premium plan and pro", PRO, "premium", [grant("pro")], True, True, None, (True, None, "pro")),
    (
        "ended pro, active pass",
        PRO,
        "premium",
        [grant("pro", ends_at=T0), NFL_PASS],
        True,
        True,
        "nfl",
        (False, None, None),
    ),
]


@pytest.mark.parametrize(
    ("feature", "plan", "held", "gating", "keys_on", "league", "expected"),
    [row[1:] for row in RESOLVE_TABLE],
    ids=[row[0] for row in RESOLVE_TABLE],
)
def test_resolve_table(
    feature: Feature,
    plan: str | None,
    held: list[GrantFacts],
    gating: bool,
    keys_on: bool,
    league: str | None,
    expected: tuple[bool, int | None, str | None],
) -> None:
    answer = resolve(
        feature, plan=plan, grants=held, now=T0, gating=gating, keys_on=keys_on, league=league
    )
    assert (answer.entitlement.enabled, answer.entitlement.limit, answer.via) == expected
    # The order of the grants never changes the answer.
    reverse = resolve(
        feature,
        plan=plan,
        grants=list(reversed(held)),
        now=T0,
        gating=gating,
        keys_on=keys_on,
        league=league,
    )
    assert reverse == answer


B2B_TABLE: list[tuple[str, Feature, list[GrantFacts], Any]] = [
    ("active b2b", B2B, [grant("b2b")], (True, 500, "b2b")),
    ("b2b gives no user column", PREMIUM, [grant("b2b")], (False, None, None)),
    ("no grant", B2B, [], (False, None, None)),
    ("premium row on an organisation", B2B, [grant("premium")], (False, None, None)),
    ("pro row on an organisation", B2B, [grant("pro")], (False, None, None)),
    ("pro row on an organisation, pro feature", PRO, [grant("pro")], (False, None, None)),
    ("b2b with a league", B2B, [grant("b2b", league="nfl")], (False, None, None)),
    ("b2b revoked", B2B, [grant("b2b", revoked_at=T0)], (False, None, None)),
    ("b2b ended", B2B, [grant("b2b", ends_at=T0)], (False, None, None)),
    ("b2b not started", B2B, [grant("b2b", starts_at=T0 + SECOND)], (False, None, None)),
]


@pytest.mark.parametrize(
    ("feature", "held", "expected"), [r[1:] for r in B2B_TABLE], ids=[r[0] for r in B2B_TABLE]
)
def test_resolve_b2b_table(
    feature: Feature, held: list[GrantFacts], expected: tuple[bool, int | None, str | None]
) -> None:
    answer = resolve_b2b(feature, grants=held, now=T0)
    assert (answer.entitlement.enabled, answer.entitlement.limit, answer.via) == expected


# ------------------------------------------------------ hard to misuse
def test_access_misuse_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, feature in TEST_FEATURES.items():
        monkeypatch.setitem(catalog.CATALOG, key, feature)
    ent = Entitlements(plan="free", now=T0, gating=True, keys_on=True)
    refused = ent.check("test.premium")
    allowed = ent.check("test.tiered")
    for access in (refused, allowed):
        with pytest.raises(TypeError):
            bool(access)
        with pytest.raises(TypeError):
            if access:  # the mistake this guards against
                pass
    # A refusal has no allowance: arithmetic on it also refuses.
    assert (refused.enabled, refused.limit, refused.via) == (False, 0, None)
    assert (allowed.enabled, allowed.limit, allowed.via) == (True, 3, "free")
    # A feature that is not in the catalog is a programming error, loud and closed,
    # never a silent "no" (that would hide a paid part from everyone).
    with pytest.raises(KeyError):
        ent.check("test.premuim")
    with pytest.raises(KeyError):
        ent.require("test.premuim")
    with pytest.raises(KeyError):
        require_entitlement("test.premuim")
    with pytest.raises(KeyError):
        require_b2b("test.premuim")
    with pytest.raises(KeyError):
        OrganizationEntitlements(None, [], T0).check("test.premuim")  # type: ignore[arg-type]
    # A per-league feature cannot be declared as a route dependency: the route must
    # pass the league, or a pass would never count.
    with pytest.raises(ValueError, match="per-league"):
        require_entitlement("test.league")


def test_require_needs_an_account_even_where_free_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``require`` and ``require_entitlement`` imply sign-in, as ``require_entitlement``
    did before P0.3: a route behind them never opens its free tier to visitors by
    accident. ``check()`` still gives a visitor the free column, for parts open to all."""
    for key, feature in TEST_FEATURES.items():
        monkeypatch.setitem(catalog.CATALOG, key, feature)
    for gating in (True, False):
        visitor = Entitlements(plan=None, now=T0, gating=gating, keys_on=True)
        assert visitor.check("test.tiered") == Access("test.tiered", True, 3, "free")
        for feature, league in (
            ("test.tiered", None),
            ("test.premium", None),
            ("test.league", "nfl"),
        ):
            with pytest.raises(ApiError) as refused:
                visitor.require(feature, league=league)
            assert (refused.value.status_code, refused.value.code) == (401, "not_authenticated")
        # Still loud for a feature that is not in the catalog, signed in or not.
        with pytest.raises(KeyError):
            visitor.require("test.premuim")
        account = Entitlements(plan="free", now=T0, gating=gating, keys_on=True)
        assert account.require("test.tiered").enabled is True


def test_allowance_reached_names_the_first_more_generous_tier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, feature in TEST_FEATURES.items():
        monkeypatch.setitem(catalog.CATALOG, key, feature)
    capped = Feature(free=Entitlement(True, 3), premium=ON, pro=ON)
    monkeypatch.setitem(catalog.CATALOG, "test.capped", capped)

    def required(plan: str, held: list[GrantFacts], feature: str) -> object:
        ent = Entitlements(plan=plan, grants=held, now=T0, gating=True, keys_on=True)
        error = allowance_reached(ent.check(feature))
        assert (error.status_code, error.code) == (403, "allowance_reached")
        assert error.details["feature"] == feature  # type: ignore[index]
        return error.details

    assert required("free", [], "test.capped") == {
        "feature": "test.capped",
        "limit": 3,
        "required_plan": "premium",
    }
    # Nothing is more generous than no limit.
    assert required("premium", [], "test.capped")["required_plan"] is None  # type: ignore[index]
    # Pro's 5 is beaten by Premium's 10, so Premium is named, not Pro.
    pro = required("free", [grant("pro")], "test.tiered")
    assert pro == {"feature": "test.tiered", "limit": 5, "required_plan": "premium"}
    assert required("free", [], "test.tiered")["required_plan"] == "premium"  # type: ignore[index]
    assert required("premium", [], "test.tiered")["required_plan"] is None  # type: ignore[index]


# ------------------------------------------------------ through the API
@dataclass
class Env:
    client: TestClient
    provider: ControlledProvider
    admin: Headers

    def flag(self, key: str, on: bool) -> None:
        set_flag(self.client, self.admin, key, on)

    def user(self, email: str) -> tuple[Headers, str]:
        account = register(self.client, email)
        return {"Authorization": f"Bearer {account['access_token']}"}, account["user"]["id"]

    def grant(self, **body: Any) -> dict[str, Any]:
        response = self.client.post("/v1/admin/grants", json=body, headers=self.admin)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    def audit(self, action: str) -> list[AuditLog]:
        app = self.client.app
        with app.state.session_factory() as db:  # type: ignore[attr-defined]
            return list(
                db.scalars(
                    select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at)
                )
            )


@pytest.fixture
def env(make_app: AppFactory, monkeypatch: pytest.MonkeyPatch) -> Iterator[Env]:
    """An app at ``T0`` with the test features and a route behind each form of the
    helper. ``entitlement_keys`` and ``premium_gating`` are both on."""
    for key, feature in TEST_FEATURES.items():
        monkeypatch.setitem(catalog.CATALOG, key, feature)
    provider = ControlledProvider(T0)
    app = make_app(admin_emails=ADMIN_EMAIL, provider=provider)

    @app.get("/v1/_test/pro")
    def pro(access: Access = Depends(require_entitlement("test.pro_only"))) -> dict[str, Any]:
        return {"via": access.via}

    @app.get("/v1/_test/league")
    def league(ent: EntitlementsDep, league: str) -> dict[str, Any]:
        return {"via": ent.require("test.league", league=league).via}

    with ExitStack() as stack:
        client = stack.enter_context(TestClient(app))
        admin = admin_headers(client)
        world = Env(client=client, provider=provider, admin=admin)
        world.flag("entitlement_keys", True)
        world.flag("premium_gating", True)
        yield world


def test_a_grant_starts_and_ends_on_its_stated_instants(env: Env) -> None:
    client = env.client
    user, user_id = env.user("pass@example.test")
    starts, ends = T0 + timedelta(days=1), T0 + timedelta(days=10)
    made = env.grant(
        user_id=user_id,
        key="pass",
        league="nfl",
        starts_at=starts.isoformat(),
        ends_at=ends.isoformat(),
    )
    expected = {
        starts - SECOND: ("scheduled", False),
        starts: ("active", True),
        ends - SECOND: ("active", True),
        ends: ("ended", False),
    }
    for at, (state, counts) in expected.items():
        env.provider.current = at
        listed = client.get("/v1/admin/grants", params={"user_id": user_id}, headers=env.admin)
        assert [g["state"] for g in listed.json()["grants"]] == [state], at
        document = client.get("/v1/me/entitlements", headers=user).json()
        entry = document["features"]["test.league"]
        route = client.get("/v1/_test/league", params={"league": "nfl"}, headers=user)
        other = client.get("/v1/_test/league", params={"league": "nba"}, headers=user)
        assert other.status_code == 403, at
        if counts:
            assert route.status_code == 200 and route.json() == {"via": "pass"}, at
            assert entry == {
                "enabled": False,
                "limit": None,
                "by_league": {"nfl": {"enabled": True, "limit": None}},
            }, at
            assert document["grants"] == [
                {
                    "key": "pass",
                    "league": "nfl",
                    "starts_at": made["starts_at"],
                    "ends_at": made["ends_at"],
                }
            ]
        else:
            assert route.status_code == 403, at
            assert route.json()["error"]["code"] == "plan_required"
            assert entry == {"enabled": False, "limit": None}, at
            assert document["grants"] == [], at
        # Only a per-league feature ever carries by_league.
        assert all(
            "by_league" not in value
            for key, value in document["features"].items()
            if key != "test.league"
        )


def _write_grants(env: Env, user_id: str, count: int, key: str = "pro") -> None:
    app = env.client.app
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        for _ in range(count):
            db.add(
                EntitlementGrant(
                    user_id=user_id, key=key, starts_at=T0 - timedelta(days=1), created_by="x"
                )
            )
        db.commit()


def test_flag_off_is_the_behaviour_before(env: Env) -> None:
    """Grant rows left in the table while ``entitlement_keys`` is off count for nothing,
    the document is exactly the one sent before P0.3, and every new route is off."""
    client = env.client
    user, user_id = env.user("holder@example.test")
    _write_grants(env, user_id, 1)
    _write_grants(env, user_id, 1, key="premium")
    app = client.app
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.add(
            EntitlementGrant(
                user_id=user_id,
                key="pass",
                league="nfl",
                starts_at=T0 - timedelta(days=1),
                ends_at=T0 + timedelta(days=1),
                created_by="x",
            )
        )
        db.commit()
    assert client.get("/v1/_test/pro", headers=user).status_code == 200
    env.flag("entitlement_keys", False)

    # premium_gating on: the pro holder is refused, as everyone was before.
    refused = client.get("/v1/_test/pro", headers=user)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "plan_required"
    assert client.get("/v1/_test/league", params={"league": "nfl"}, headers=user).status_code == 403
    body = client.get("/v1/me/entitlements", headers=user).json()
    assert list(body) == ["plan", "preview", "features"]
    assert body["plan"] == "free" and body["preview"] is False
    assert all(list(value) == ["enabled", "limit"] for value in body["features"].values())
    shipped = {key: body["features"][key] for key in body["features"] if key in TEST_FEATURES}
    assert shipped == {
        "test.premium": {"enabled": False, "limit": None},
        "test.pro_only": {"enabled": False, "limit": None},
        "test.league": {"enabled": False, "limit": None},
        "test.tiered": {"enabled": True, "limit": 3},
        "test.b2b": {"enabled": False, "limit": None},
    }
    # premium_gating off as well: today's preview.
    env.flag("premium_gating", False)
    preview = client.get("/v1/me/entitlements", headers=user).json()
    assert list(preview) == ["plan", "preview", "features"] and preview["preview"] is True

    # Every route this item added answers 404 feature_disabled, administrator or not.
    routes = [
        ("POST", "/v1/admin/grants", {"user_id": user_id, "key": "pro"}),
        ("GET", "/v1/admin/grants", None),
        ("POST", "/v1/admin/grants/x/revoke", None),
        ("POST", "/v1/admin/organizations", {"name": "Example"}),
        ("GET", "/v1/admin/organizations", None),
        ("POST", "/v1/admin/organizations/x/keys", {"label": "bot"}),
        ("POST", "/v1/admin/organization-keys/x/revoke", None),
    ]
    for method, path, payload in routes:
        response = client.request(method, path, json=payload, headers=env.admin)
        assert response.status_code == 404, (path, response.text)
        assert response.json()["error"] == {
            "code": "feature_disabled",
            "message": response.json()["error"]["message"],
            "details": {"flag": "entitlement_keys"},
        }
        # The role is checked first: someone who is not an administrator learns nothing.
        assert client.request(method, path, json=payload, headers=user).status_code == 403
    b2b = client.get("/v1/b2b/entitlements", headers={"Authorization": "Bearer ovk_x"})
    assert b2b.status_code == 404 and b2b.json()["error"]["code"] == "feature_disabled"


def test_more_live_grants_than_the_cap_count_for_nothing(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    """Only a direct write to the table can pass the cap (the route refuses). Then the
    resolver cannot know which rows are right, so it answers from the plan alone."""
    _, user_id = env.user("many@example.test")
    _write_grants(env, user_id, MAX_LIVE_GRANTS)
    app = env.client.app
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, user_id)
        ent = entitlements_of(db, user, T0, app.state.settings)  # type: ignore[attr-defined]
        assert ent.check("test.pro_only").enabled is True
    _write_grants(env, user_id, 1)
    caplog.set_level(logging.WARNING, logger="oddvex.entitlements")
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, user_id)
        ent = entitlements_of(db, user, T0, app.state.settings)  # type: ignore[attr-defined]
        assert ent.check("test.pro_only").enabled is False
        assert ent.active_grants == ()
    assert [r.getMessage() for r in caplog.records] == ["entitlement_grants_over_cap"]


def test_the_document_lists_only_grants_that_count(env: Env) -> None:
    """``grants`` in ``GET /v1/me/entitlements`` uses the resolver's own test, so a row
    that gives nothing (only a direct write to the table can make one) is not listed as
    if it counted."""
    client = env.client
    user, user_id = env.user("odd-rows@example.test")
    made = env.grant(user_id=user_id, key="pro")
    app = client.app
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        for key, league, ends_at in (
            ("pass", "nfl", None),  # a pass with no end
            ("pass", None, END),  # a pass with no league
            ("b2b", None, None),  # an organisation's key on an account
            ("premium", "nfl", None),  # premium with a league
            ("gold", None, None),  # a key the resolver does not know
        ):
            db.add(
                EntitlementGrant(
                    user_id=user_id,
                    key=key,
                    league=league,
                    starts_at=T0 - timedelta(days=1),
                    ends_at=ends_at,
                    created_by="x",
                )
            )
        db.commit()
    document = client.get("/v1/me/entitlements", headers=user).json()
    assert document["grants"] == [
        {"key": "pro", "league": None, "starts_at": made["starts_at"], "ends_at": None}
    ]
    assert document["features"]["test.premium"] == {"enabled": True, "limit": None}
    assert document["features"]["test.league"] == {"enabled": True, "limit": None}
    # The same rule, without the database: only rows that give something are listed.
    rows = [grant("pass", league="nfl"), grant("b2b"), grant("premium", league="nfl"), NFL_PASS]
    ent = Entitlements(plan="free", grants=rows, now=T0, gating=True, keys_on=True)
    assert ent.active_grants == (NFL_PASS,)


def test_grant_creation_rules(env: Env) -> None:
    client = env.client
    _, user_id = env.user("rules@example.test")
    organization = client.post(
        "/v1/admin/organizations", json={"name": "Example Publisher"}, headers=env.admin
    ).json()
    later = (T0 + timedelta(days=5)).isoformat()
    invalid: list[dict[str, Any]] = [
        {"key": "pro"},  # no holder
        {"user_id": user_id, "organization_id": organization["id"], "key": "pro"},
        {"user_id": user_id, "key": "b2b"},
        {"organization_id": organization["id"], "key": "pro"},
        {"user_id": user_id, "key": "gold"},
        {"user_id": user_id, "key": "pass", "ends_at": later},  # no league
        {"user_id": user_id, "key": "pass", "league": "nfl"},  # no end
        {"user_id": user_id, "key": "premium", "league": "nfl"},
        {"user_id": user_id, "key": "pass", "league": "cricket", "ends_at": later},
        {"user_id": user_id, "key": "pro", "ends_at": "2026-09-05T12:00:00"},  # no zone
        {"user_id": user_id, "key": "pro", "ends_at": T0.isoformat()},  # not after now
        {"user_id": user_id, "key": "pro", "starts_at": later, "ends_at": later},
        {"user_id": user_id, "key": "pro", "end_at": later},  # a misspelt field
    ]
    for body in invalid:
        response = client.post("/v1/admin/grants", json=body, headers=env.admin)
        assert response.status_code == 422, (body, response.text)
        assert response.json()["error"]["code"] == "validation_error", body
    missing = client.post(
        "/v1/admin/grants", json={"user_id": "n" * 32, "key": "pro"}, headers=env.admin
    )
    assert missing.status_code == 404
    missing = client.post(
        "/v1/admin/grants", json={"organization_id": "n" * 32, "key": "b2b"}, headers=env.admin
    )
    assert missing.status_code == 404
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        assert db.scalars(select(EntitlementGrant)).all() == []

    # A start in the past is allowed (a grant can be recorded late); it defaults to now.
    past = env.grant(user_id=user_id, key="premium", starts_at=(T0 - timedelta(days=3)).isoformat())
    assert past["state"] == "active"
    now = env.grant(user_id=user_id, key="pro")
    assert now["starts_at"] == T0.isoformat().replace("+00:00", "Z")
    assert now["ends_at"] is None and now["created_by"] and now["revoked_at"] is None
    assert env.grant(organization_id=organization["id"], key="b2b")["user_id"] is None


def test_grant_limits(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    client = env.client
    _, user_id = env.user("limits@example.test")
    made = [env.grant(user_id=user_id, key="pro") for _ in range(MAX_LIVE_GRANTS)]
    over = client.post(
        "/v1/admin/grants", json={"user_id": user_id, "key": "pro"}, headers=env.admin
    )
    assert over.status_code == 409 and over.json()["error"]["code"] == "grant_limit_reached"
    # A revoked or ended grant is no longer live.
    revoked = client.post(f"/v1/admin/grants/{made[0]['id']}/revoke", headers=env.admin)
    assert revoked.status_code == 200 and revoked.json()["state"] == "revoked"
    short = env.grant(user_id=user_id, key="pro", ends_at=(T0 + SECOND).isoformat())
    env.provider.current = T0 + SECOND
    assert short["id"]
    env.grant(user_id=user_id, key="pro")
    # Rows in all, history included (the real number is 100; a smaller one here).
    assert grants.MAX_GRANT_ROWS == 100
    monkeypatch.setattr(grants, "MAX_GRANT_ROWS", MAX_LIVE_GRANTS + 2)
    for g in made[1:3]:
        client.post(f"/v1/admin/grants/{g['id']}/revoke", headers=env.admin)
    over = client.post(
        "/v1/admin/grants", json={"user_id": user_id, "key": "pro"}, headers=env.admin
    )
    assert over.status_code == 409 and over.json()["error"]["code"] == "grant_limit_reached"
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        rows = db.scalars(select(EntitlementGrant).where(EntitlementGrant.user_id == user_id))
        assert len(list(rows)) == MAX_LIVE_GRANTS + 2  # nothing was pruned


def test_revoke_and_list_grants_are_audited(env: Env) -> None:
    client = env.client
    _, ada = env.user("ada@example.test")
    _, bob = env.user("bob@example.test")
    first = env.grant(user_id=ada, key="pro")
    env.provider.current = T0 + SECOND
    second = env.grant(
        user_id=bob, key="pass", league="nba", ends_at=(T0 + timedelta(days=2)).isoformat()
    )
    for _ in range(2):
        response = client.post(f"/v1/admin/grants/{first['id']}/revoke", headers=env.admin)
        assert response.status_code == 200 and response.json()["revoked_by"] == first["created_by"]
    assert client.post("/v1/admin/grants/nope/revoke", headers=env.admin).status_code == 404
    (created_a, created_b) = env.audit("admin.grant_created")
    assert created_a.entity_id == first["id"] and created_a.user_id == first["created_by"]
    assert created_a.details == {
        "holder": "user",
        "holder_id": ada,
        "key": "pro",
        "league": None,
        "starts_at": T0.isoformat(),
        "ends_at": None,
    }
    assert created_b.details["league"] == "nba"  # type: ignore[index]
    # The second revoke changed nothing and wrote nothing.
    (revoked,) = env.audit("admin.grant_revoked")
    assert revoked.details == {"holder": "user", "holder_id": ada, "key": "pro"}

    # Without a filter: every grant, newest first. Paged.
    listed = client.get("/v1/admin/grants", headers=env.admin).json()
    assert listed["total"] == 2 and [g["id"] for g in listed["grants"]] == [
        second["id"],
        first["id"],
    ]
    page = client.get("/v1/admin/grants", params={"limit": 1, "offset": 1}, headers=env.admin)
    assert [g["id"] for g in page.json()["grants"]] == [first["id"]]
    live = client.get("/v1/admin/grants", params={"live_only": True}, headers=env.admin).json()
    assert [g["id"] for g in live["grants"]] == [second["id"]]
    mine = client.get("/v1/admin/grants", params={"user_id": ada}, headers=env.admin).json()
    assert mine["total"] == 1 and mine["grants"][0]["state"] == "revoked"
    assert (
        client.get("/v1/admin/grants", params={"limit": 201}, headers=env.admin).status_code == 422
    )
    assert len(env.audit("admin.read")) >= 4


def test_every_administrator_route_refuses_others(env: Env) -> None:
    client = env.client
    user, _ = env.user("someone@example.test")
    routes = [
        ("POST", "/v1/admin/grants"),
        ("GET", "/v1/admin/grants"),
        ("POST", "/v1/admin/grants/x/revoke"),
        ("POST", "/v1/admin/organizations"),
        ("GET", "/v1/admin/organizations"),
        ("POST", "/v1/admin/organizations/x/keys"),
        ("POST", "/v1/admin/organization-keys/x/revoke"),
    ]
    for method, path in routes:
        signed_out = client.request(method, path, json={})
        assert signed_out.status_code == 401, path
        assert signed_out.json()["error"]["code"] == "not_authenticated"
        not_admin = client.request(method, path, json={}, headers=user)
        assert not_admin.status_code == 403 and not_admin.json()["error"]["code"] == "forbidden"


def test_export_and_deletion_of_an_account_with_grants(env: Env) -> None:
    client = env.client
    user, user_id = env.user("export@example.test")
    plain, _ = env.user("plain@example.test")
    first = env.grant(user_id=user_id, key="pro")
    client.post(f"/v1/admin/grants/{first['id']}/revoke", headers=env.admin)
    env.provider.current = T0 + SECOND  # oldest first in the export
    env.grant(
        user_id=user_id, key="pass", league="nfl", ends_at=(T0 + timedelta(days=3)).isoformat()
    )

    exported = client.get("/v1/me/export", headers=user).json()
    assert [(g["key"], g["league"]) for g in exported["entitlement_grants"]] == [
        ("pro", None),
        ("pass", "nfl"),
    ]
    assert set(exported["entitlement_grants"][0]) == {
        "key",
        "league",
        "starts_at",
        "ends_at",
        "created_at",
        "revoked_at",
    }  # no administrator id
    assert exported["entitlement_grants"][0]["revoked_at"] is not None
    # Rows from a time the flag was on are exported while it is off: they are the
    # account's data.
    env.flag("entitlement_keys", False)
    assert len(client.get("/v1/me/export", headers=user).json()["entitlement_grants"]) == 2
    # An account that never had a grant exports an empty list.
    assert client.get("/v1/me/export", headers=plain).json()["entitlement_grants"] == []

    assert rows_of_user(client, user_id)["entitlement_grants.user_id"] == 2
    assert client.delete("/v1/me", headers=user).status_code == 204
    assert rows_of_user(client, user_id) == {}
