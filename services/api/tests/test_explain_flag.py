"""F07: the ``tap_to_explain`` flag (which needs ``calculation_provenance``), the
``tap_to_explain`` entitlement and who the public route treats as a visitor, and the rate
limit, which is checked before the flag."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from oddvex_api.auth.security import create_access_token
from oddvex_api.db.models import AuditLog, User
from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature
from oddvex_api.flags import catalog as flag_catalog

from .conftest import AppFactory, admin_headers, register, set_flag
from .explain_support import PROVENANCE, explain_on
from .provenance_support import (
    BASELINE_CASES,
    build_tracker_accounts,
    flagged_clients,
    run_case,
    set_flag_on,
)

ODDS = {"odds": [-110, -105]}
ROUTES = (
    ("post", "/v1/explain"),
    ("post", "/v1/bets/explain"),
    ("get", "/v1/explain/why"),
)


def _issued(client: TestClient) -> dict[str, Any]:
    response = client.post("/v1/quant/no-vig", params={"provenance": "true"}, json=ODDS)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _explain(
    client: TestClient, issued: dict[str, Any], headers: dict[str, str] | None = None
) -> Any:
    return client.post(
        "/v1/explain",
        json={"provenance": issued["provenance"], "path": "hold", "shown": issued["hold"]},
        headers=headers or {},
    )


# ---------------------------------------------------------------------- flag
def test_the_flag_is_off_by_default_and_needs_provenance() -> None:
    spec = flag_catalog.KNOWN_FLAGS["tap_to_explain"]
    assert spec.default is False
    assert spec.requires == ("calculation_provenance",)
    assert all(
        required in flag_catalog.KNOWN_FLAGS
        for s in flag_catalog.KNOWN_FLAGS.values()
        for required in s.requires
    )


def test_every_route_is_absent_while_the_flag_is_off(client: TestClient) -> None:
    for method, path in ROUTES:
        response = getattr(client, method)(path, **({"json": {}} if method == "post" else {}))
        assert response.status_code == 404, (path, response.text)
        assert response.json()["error"]["details"] == {"flag": "tap_to_explain"}


def test_the_flag_reads_off_while_provenance_is_off(admin_client: TestClient) -> None:
    admin = admin_headers(admin_client)
    set_flag(admin_client, admin, "tap_to_explain", True)
    assert admin_client.get("/v1/explain/why").status_code == 404
    public = admin_client.get("/v1/flags").json()["flags"]
    assert public["tap_to_explain"] is False
    listed = {
        f["key"]: f for f in admin_client.get("/v1/admin/flags", headers=admin).json()["items"]
    }
    assert (
        listed["tap_to_explain"]["reads_off_because"]
        == "Reads as off: needs calculation_provenance"
    )
    assert listed["calculation_provenance"]["reads_off_because"] is None

    set_flag(admin_client, admin, "calculation_provenance", True)
    assert admin_client.get("/v1/explain/why").status_code == 200
    public = admin_client.get("/v1/flags").json()["flags"]
    assert public["tap_to_explain"] is True
    listed = {
        f["key"]: f for f in admin_client.get("/v1/admin/flags", headers=admin).json()["items"]
    }
    assert listed["tap_to_explain"]["reads_off_because"] is None


def test_the_rate_limit_is_checked_before_the_flag(make_app: AppFactory) -> None:
    app = make_app(rate_limit_enabled=True, rate_limit_explain_per_minute=2)
    with TestClient(app) as client:
        codes = [client.get("/v1/explain/why").status_code for _ in range(3)]
    assert codes == [404, 404, 429]


# ------------------------------------------------------------------ entitlement
def test_the_shipped_catalog_opens_explanations_to_everyone(admin_client: TestClient) -> None:
    feature = catalog.CATALOG["tap_to_explain"]
    assert feature.free == feature.premium == feature.pro == Entitlement(True)
    admin = admin_headers(admin_client)
    explain_on(admin_client)
    set_flag(admin_client, admin, "premium_gating", True)
    issued = _issued(admin_client)
    free = {
        "Authorization": f"Bearer {register(admin_client, 'free@example.test')['access_token']}"
    }
    assert _explain(admin_client, issued).status_code == 200
    assert _explain(admin_client, issued, free).status_code == 200
    # A broken token on a public route is a visitor, not a 401.
    assert (
        _explain(admin_client, issued, {"Authorization": "Bearer not-a-token"}).status_code == 200
    )


@pytest.fixture
def premium_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        catalog.CATALOG,
        "tap_to_explain",
        Feature(free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)),
    )


def _audit_rows(client: TestClient) -> int:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        return int(db.scalar(select(func.count()).select_from(AuditLog)) or 0)


def test_a_stale_premium_token_is_a_visitor_and_nothing_is_written(
    admin_client: TestClient, premium_only: None
) -> None:
    client = admin_client
    admin = admin_headers(client)
    explain_on(client)
    set_flag(client, admin, "premium_gating", True)
    account = register(client, "member@example.test")
    user_id = client.get(
        "/v1/me", headers={"Authorization": f"Bearer {account['access_token']}"}
    ).json()["id"]
    assert (
        client.put(
            f"/v1/admin/users/{user_id}/plan", json={"plan": "premium"}, headers=admin
        ).status_code
        == 200
    )
    member = {"Authorization": f"Bearer {account['access_token']}"}
    issued = _issued(client)

    refused = _explain(client, issued)
    assert refused.status_code == 403
    assert refused.json()["error"]["details"] == {
        "feature": "tap_to_explain",
        "plan": None,
        "required_plan": "premium",
    }
    free = {"Authorization": f"Bearer {register(client, 'free@example.test')['access_token']}"}
    assert _explain(client, issued, free).json()["error"]["details"]["plan"] == "free"
    assert _explain(client, issued, member).status_code == 200

    settings = client.app.state.settings  # type: ignore[attr-defined]
    expired, _ = create_access_token(
        user_id, "user", settings.jwt_secret, 1, now=datetime.now(UTC) - timedelta(hours=1)
    )
    before = _audit_rows(client)
    assert _explain(client, issued, {"Authorization": f"Bearer {expired}"}).status_code == 403

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, user_id)
        assert user is not None
        user.token_version += 1
        db.commit()
    assert _explain(client, issued, member).status_code == 403  # an old token version

    current, _ = create_access_token(user_id, "user", settings.jwt_secret, 15, token_version=1)
    assert _explain(client, issued, {"Authorization": f"Bearer {current}"}).status_code == 200
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, user_id)
        assert user is not None
        user.status = "suspended"
        db.commit()
    assert _explain(client, issued, {"Authorization": f"Bearer {current}"}).status_code == 403
    assert _audit_rows(client) == before


def test_the_bets_route_needs_the_entitlement_too(
    admin_client: TestClient, premium_only: None
) -> None:
    client = admin_client
    admin = admin_headers(client)
    explain_on(client)
    set_flag(client, admin, "premium_gating", True)
    free = {"Authorization": f"Bearer {register(client, 'free@example.test')['access_token']}"}
    refused = client.post(
        "/v1/bets/explain",
        json={"source": "summary", "path": "totals.staked", "shown": 0},
        headers=free,
    )
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "plan_required"


def test_a_suspended_account_cannot_explain_its_bets(client: TestClient) -> None:
    explain_on(client)
    account = register(client, "held@example.test")
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, account["user"]["id"])
        assert user is not None
        user.status = "suspended"
        db.commit()
    refused = client.post(
        "/v1/bets/explain",
        json={"source": "summary", "path": "totals.staked", "shown": 0},
        headers=headers,
    )
    assert refused.status_code == 401 and refused.json()["error"]["code"] == "account_suspended"


# ------------------------------------------------- P0.2's answers with the flag off
def _provenance_members(document: Any) -> list[dict[str, Any]]:
    """Every provenance member in a response body."""
    found: list[dict[str, Any]] = []
    stack = [document]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            member = node.get("provenance")
            if isinstance(member, dict):
                found.append(member)
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return found


def _untagged(document: Any) -> Any:
    """``document`` with ``carrier`` and ``tag`` taken out of every provenance member."""
    copy = json.loads(json.dumps(document))
    for member in _provenance_members(copy):
        member.pop("carrier", None)
        member.pop("tag", None)
    return copy


def test_with_the_flag_off_provenance_answers_are_p0_2s_own(make_app: AppFactory) -> None:
    """With ``calculation_provenance`` on and ``tap_to_explain`` off, every
    ``provenance=true`` answer of P0.2's recording carries no ``carrier`` or ``tag``: it is
    the answer before F07, byte for byte (nothing is tagged, nothing more is charged to
    the budget, nothing is encoded again). Switching the flag on adds exactly those two
    members and changes nothing else."""
    with flagged_clients(make_app) as clients:
        accounts = build_tracker_accounts(clients("frozen"), PROVENANCE)
        off: dict[str, bytes] = {}
        for case in BASELINE_CASES:
            status, content = run_case(case, clients(case.clock), accounts, PROVENANCE)
            assert status in (200, 201), (case.name, content[:300])
            off[case.name] = content
            members = _provenance_members(json.loads(content))
            assert members, case.name
            assert not any("carrier" in m or "tag" in m for m in members), case.name
        for clock in ("frozen", "later"):
            set_flag_on(clients(clock), "tap_to_explain")
        tagged = 0
        for case in BASELINE_CASES:
            if case.captured is not None:  # a write, made once above
                continue
            status, content = run_case(case, clients(case.clock), accounts, PROVENANCE)
            assert status == 200, case.name
            on = json.loads(content)
            tagged += sum(1 for m in _provenance_members(on) if "tag" in m)
            assert _untagged(on) == json.loads(off[case.name]), case.name
        assert tagged > 0


@pytest.mark.parametrize("explain", [False, True])
def test_the_provenance_parameter_still_reads_its_flags_in_one_statement(
    client: TestClient, explain: bool
) -> None:
    """P0.2's parameter ran one ``feature_flags`` SELECT; reading ``tap_to_explain`` with
    it adds no statement, on or off."""
    from sqlalchemy import event

    set_flag_on(client)
    if explain:
        set_flag_on(client, "tap_to_explain")
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement.lower())

    engine = client.app.state.engine  # type: ignore[attr-defined]
    event.listen(engine, "before_cursor_execute", record)
    try:
        issued = _issued(client)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(statements) == 1 and "feature_flags" in statements[0]
    assert ("tag" in issued["provenance"]) is explain


@pytest.mark.parametrize("provenance", [None, False, True])
@pytest.mark.parametrize("explain", [None, False, True])
def test_flags_on_answers_as_is_enabled(
    client: TestClient, provenance: bool | None, explain: bool | None
) -> None:
    """The one-query reader gives the answer :func:`is_enabled` gives, ``requires``
    included, for every stored state of the two flags (``None``: no row, the default)."""
    from oddvex_api.flags.service import flags_on, is_enabled
    from oddvex_api.flags.service import set_flag as store

    keys = ("calculation_provenance", "tap_to_explain")
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        for key, state in zip(keys, (provenance, explain), strict=True):
            if state is not None:
                store(db, key, state)
        db.commit()
        expected = {key: is_enabled(db, key, settings) for key in keys}
        assert flags_on(db, keys, settings) == expected
        assert flags_on(db, ("tap_to_explain",), settings) == {
            "tap_to_explain": expected["tap_to_explain"]
        }
    assert expected["tap_to_explain"] is bool(provenance and explain)
