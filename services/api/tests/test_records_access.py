"""F05: the flags, the entitlement (with its one-time unlock) and the data rights of the
records pack."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from oddvex_api.db import RecordsStatement, RecordsStatementRow
from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature
from oddvex_api.entitlements.service import GrantFacts, resolve
from oddvex_api.providers import SyntheticProvider

from .conftest import ADMIN_EMAIL, AppFactory, admin_headers
from .records_support import (
    NEW_YEAR_2027,
    STATEMENT_Q1,
    A,
    account,
    enable,
    import_file,
    records_client,
    seed_bets,
    simple_bet,
)

ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/v1/records?tz=UTC", None),
    ("POST", "/v1/records/statement-headers", {"csv": "a,b\n1,2\n"}),
    ("POST", "/v1/records/statements", {**STATEMENT_Q1, "csv": "Date,Net\n01/02/2026,1.00\n"}),
    ("DELETE", "/v1/records/statements/nope", None),
    ("GET", "/v1/records/tax-years/2026?tz=UTC", None),
    ("GET", "/v1/records/tax-years/2026/export?tz=UTC&format=pdf", None),
]


def _call(client: TestClient, method: str, path: str, body: Any, headers: Any) -> Any:
    return client.request(method, path, json=body, headers=headers)


# ------------------------------------------------------------------------ flags
def test_flag_off_answers_404_on_every_route_and_reads_no_records_table(
    make_app: AppFactory,
) -> None:
    provider = SyntheticProvider(seed=20260101, clock=lambda: NEW_YEAR_2027)
    with TestClient(make_app(provider=provider)) as client:
        headers, _ = account(client)
        statements: list[str] = []
        engine = client.app.state.engine  # type: ignore[attr-defined]

        def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            for method, path, body in ROUTES:
                for who in (headers, None):
                    response = _call(client, method, path, body, who)
                    assert response.status_code == 404, (path, response.text)
                    assert response.json()["error"] == {
                        "code": "feature_disabled",
                        "message": "This feature is not available",
                        "details": {"flag": "records_pack"},
                    }
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert statements and not [s for s in statements if "records_" in s]
        assert client.get("/v1/flags").json()["flags"]["records_pack"] is False


def test_flag_on_needs_a_signed_in_account(make_app: AppFactory) -> None:
    with records_client(make_app, NEW_YEAR_2027) as client:
        for method, path, body in ROUTES:
            response = _call(client, method, path, body, None)
            assert response.status_code == 401, path


def test_flag_on_refuses_a_suspended_account(make_app: AppFactory) -> None:
    with records_client(make_app, NEW_YEAR_2027, admin_emails=ADMIN_EMAIL) as client:
        admin = admin_headers(client)
        headers, user_id = account(client)
        response = client.post(
            f"/v1/admin/users/{user_id}/suspend", json={"reason": "Test"}, headers=admin
        )
        assert response.status_code == 200, response.text
        for method, path, body in ROUTES:
            response = _call(client, method, path, body, headers)
            assert response.status_code == 401, path
            assert response.json()["error"]["code"] == "account_suspended", path


def test_tax_estimate_alone_does_nothing(make_app: AppFactory) -> None:
    provider = SyntheticProvider(seed=20260101, clock=lambda: NEW_YEAR_2027)
    with TestClient(make_app(provider=provider)) as client:
        enable(client, "tax_estimate")
        headers, _ = account(client)
        response = client.get("/v1/records/tax-years/2026?tz=UTC", headers=headers)
        assert response.status_code == 404


# ---------------------------------------------------------------- entitlement
@pytest.fixture
def gated(make_app: AppFactory):  # type: ignore[no-untyped-def]
    with records_client(make_app, NEW_YEAR_2027, admin_emails=ADMIN_EMAIL) as client:
        enable(client, "premium_gating")
        yield client


def _plan_required(response: Any) -> None:
    assert response.status_code == 403, response.text
    error = response.json()["error"]
    assert error["code"] == "plan_required"
    assert error["details"]["required_plan"] == "premium"
    assert error["details"]["feature"] == "records_pack"


def test_a_free_plan_is_refused_the_paid_routes_but_keeps_its_data(gated: TestClient) -> None:
    headers, _ = account(gated)
    for method, path, body in ROUTES:
        response = _call(gated, method, path, body, headers)
        if path.startswith("/v1/records?"):
            assert response.status_code == 200
        elif method == "DELETE":
            assert response.status_code == 404  # not found: no entitlement needed
        else:
            _plan_required(response)
    me = gated.get("/v1/me/entitlements", headers=headers).json()
    assert me["features"]["records_pack"] == {"enabled": False, "limit": None}


def test_premium_opens_the_records_pack(gated: TestClient) -> None:
    admin = admin_headers(gated)
    headers, user_id = account(gated)
    response = gated.put(f"/v1/admin/users/{user_id}/plan", json={"plan": "premium"}, headers=admin)
    assert response.status_code == 200, response.text
    assert gated.get("/v1/records/tax-years/2026?tz=UTC", headers=headers).status_code == 200


def test_the_one_time_unlock_opens_it_only_while_keys_are_on(gated: TestClient) -> None:
    admin = admin_headers(gated)
    headers, user_id = account(gated)
    path = "/v1/records/tax-years/2026?tz=UTC"
    enable(gated, "entitlement_keys")
    created = gated.post(
        "/v1/admin/grants", json={"user_id": user_id, "key": "records_unlock"}, headers=admin
    )
    assert created.status_code == 201, created.text
    assert gated.get(path, headers=headers).status_code == 200
    me = gated.get("/v1/me/entitlements", headers=headers).json()
    assert me["features"]["records_pack"]["enabled"] is True
    # It opens nothing else (every other shipped feature is free anyway).
    enable(gated, "entitlement_keys", on=False)
    _plan_required(gated.get(path, headers=headers))
    # A league is refused for an unlock.
    enable(gated, "entitlement_keys")
    refused = gated.post(
        "/v1/admin/grants",
        json={"user_id": user_id, "key": "records_unlock", "league": "nba"},
        headers=admin,
    )
    assert refused.status_code == 422


_NOW = datetime(2026, 6, 1, tzinfo=UTC)
_PREMIUM_ONLY = Feature(free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True))


def _unlock(**fields: Any) -> GrantFacts:
    return GrantFacts(
        key=fields.get("key", "records_unlock"),
        league=fields.get("league"),
        starts_at=_NOW - timedelta(days=1),
        ends_at=fields.get("ends_at"),
    )


def test_the_resolver_gives_an_unlock_only_its_own_feature() -> None:
    records = catalog.CATALOG["records_pack"]
    args: dict[str, Any] = {"plan": "free", "now": _NOW, "gating": True, "keys_on": True}
    assert resolve(records, grants=[_unlock()], **args).via == "unlock"
    assert resolve(records, grants=[_unlock(ends_at=_NOW)], **args).via is None
    assert resolve(records, grants=[_unlock(league="nba")], **args).via is None
    assert resolve(records, grants=[_unlock()], **{**args, "keys_on": False}).via is None
    assert resolve(_PREMIUM_ONLY, grants=[_unlock()], **args).via is None
    # The regression the explicit "pass" branch prevents: a per-league feature checked
    # without a league must not open for a grant whose league is also None.
    per_league = Feature(
        free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True), per_league=True
    )
    assert resolve(per_league, grants=[_unlock()], **args).via is None
    assert resolve(per_league, grants=[_unlock()], league=None, **args).via is None
    # A pass still works for its league.
    a_pass = GrantFacts("pass", "nba", _NOW - timedelta(days=1), _NOW + timedelta(days=9))
    assert resolve(per_league, grants=[a_pass], league="nba", **args).via == "pass"
    assert resolve(records, grants=[a_pass], league="nba", **args).via is None


# ---------------------------------------------------------------- data rights
def _held(client: TestClient, user_id: str) -> tuple[int, int]:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        statements = db.scalar(
            select(func.count())
            .select_from(RecordsStatement)
            .where(RecordsStatement.user_id == user_id)
        )
        rows = db.scalar(
            select(func.count())
            .select_from(RecordsStatementRow)
            .join(RecordsStatement, RecordsStatementRow.statement_id == RecordsStatement.id)
            .where(RecordsStatement.user_id == user_id)
        )
        orphans = db.scalar(
            select(func.count())
            .select_from(RecordsStatementRow)
            .outerjoin(RecordsStatement, RecordsStatementRow.statement_id == RecordsStatement.id)
            .where(RecordsStatement.id.is_(None))
        )
    assert orphans == 0
    return int(statements or 0), int(rows or 0)


def test_export_and_both_deletes_cover_statements(make_app: AppFactory) -> None:
    with records_client(make_app, NEW_YEAR_2027, admin_emails=ADMIN_EMAIL) as client:
        admin = admin_headers(client)
        owner, owner_id = account(client, "owner@example.test")
        other, other_id = account(client, "other@example.test")
        for headers in (owner, other):
            import_file(client, headers, "statement_a_2026_q1.csv", STATEMENT_Q1)
        assert _held(client, owner_id) == (1, 9) == _held(client, other_id)
        exported = client.get("/v1/me/export", headers=owner).json()
        (statement,) = exported["records_statements"]
        assert statement["label"] == STATEMENT_Q1["label"] and statement["sportsbooks"] == [A]
        assert len(statement["rows"]) == 9
        assert statement["rows"][0] == {
            "sportsbook": A,
            "settled_on": "2026-01-01",
            "profit": "100.00",
            "stake": None,
            "payout": None,
        }
        # The flag off does not hide them from the export.
        enable(client, "records_pack", on=False)
        assert len(client.get("/v1/me/export", headers=owner).json()["records_statements"]) == 1
        assert client.delete("/v1/me", headers=owner).status_code == 204
        assert _held(client, owner_id) == (0, 0)
        response = client.post(
            f"/v1/admin/users/{other_id}/delete",
            json={"reason": "Request DSR-2026-020", "confirm_email": "other@example.test"},
            headers=admin,
        )
        assert response.status_code == 204, response.text
        assert _held(client, other_id) == (0, 0)


def test_a_user_without_imports_exports_an_empty_list(make_app: AppFactory) -> None:
    with records_client(make_app, NEW_YEAR_2027) as client:
        headers, _ = account(client)
        assert client.get("/v1/me/export", headers=headers).json()["records_statements"] == []


def test_deleting_a_statement_needs_no_entitlement_and_is_audited(gated: TestClient) -> None:
    admin = admin_headers(gated)
    headers, user_id = account(gated)
    gated.put(f"/v1/admin/users/{user_id}/plan", json={"plan": "premium"}, headers=admin)
    statement = import_file(gated, headers, "statement_a_2026_q1.csv", STATEMENT_Q1)
    gated.put(f"/v1/admin/users/{user_id}/plan", json={"plan": "free"}, headers=admin)
    other, _ = account(gated, "nosy@example.test")
    assert (
        gated.delete(f"/v1/records/statements/{statement['id']}", headers=other).status_code == 404
    )
    assert (
        gated.delete(f"/v1/records/statements/{statement['id']}", headers=headers).status_code
        == 204
    )
    assert _held(gated, user_id) == (0, 0)
    audit = gated.get("/v1/me/export", headers=headers).json()["audit_log"]
    actions = [entry["action"] for entry in audit]
    assert "records.statement.import" in actions and "records.statement.delete" in actions


def test_an_import_never_changes_a_bet(make_app: AppFactory) -> None:
    with records_client(make_app, NEW_YEAR_2027) as client:
        headers, user_id = account(client)
        seed_bets(client, user_id, [simple_bet(A, "5.00", "2026-01-01T18:00:00Z")])
        before = client.get("/v1/bets", headers=headers).content
        import_file(client, headers, "statement_a_2026_q1.csv", STATEMENT_Q1)
        assert client.get("/v1/bets", headers=headers).content == before
