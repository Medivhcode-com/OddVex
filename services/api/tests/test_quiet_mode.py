"""F11 Quiet Mode routes: the flags, the two slots, no audit row, a strict body, free on
every plan, tokens, and the rate limit that applies to ending only.

The "Done when" tests are ``test_quiet_mode_surfaces.py`` and ``test_quiet_mode_channels.py``.
Synthetic ``@example.test`` accounts only; the clock is the provider's (``FROZEN_NOW``).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from oddvex_api.config import Settings
from oddvex_api.db import AuditLog, ProfileSettings
from oddvex_api.entitlements import catalog as entitlements_catalog
from oddvex_api.profile import service as profile
from oddvex_api.profile.reader import stored_row
from oddvex_api.quiet import router as quiet_router
from oddvex_api.suppression.walkers import _flat

from .conftest import FROZEN_NOW, AppFactory, admin_headers, auth_headers
from .conftest import set_flag as set_flag_by_route
from .suppression_support import set_flag

Headers = dict[str, str]
PATH = "/v1/me/quiet"
OFF = {
    "on": False,
    "source": None,
    "since": None,
    "until": None,
    "own_break": False,
    "plan_break": False,
}


def _iso(value: Any) -> str:
    return value.isoformat().replace("+00:00", "Z")


@pytest.fixture
def on(app: FastAPI, client: TestClient) -> TestClient:
    """A client of an application where ``quiet_mode`` reads as on."""
    set_flag(app, "suppression_hook", True)
    set_flag(app, "quiet_mode", True)
    return client


def _uid(client: TestClient, headers: Headers) -> str:
    return str(client.get("/v1/me", headers=headers).json()["id"])


def _rows(app: FastAPI) -> int:
    with app.state.session_factory() as db:
        return int(db.scalar(select(func.count()).select_from(ProfileSettings)) or 0)


def _row(app: FastAPI, user_id: str) -> ProfileSettings | None:
    with app.state.session_factory() as db:
        return stored_row(db, user_id)


def _audits(app: FastAPI) -> int:
    with app.state.session_factory() as db:
        return int(db.scalar(select(func.count()).select_from(AuditLog)) or 0)


def _server_quiet(app: FastAPI, user_id: str, *, source: str, until: Any = None) -> None:
    with app.state.session_factory() as db:
        profile.set_quiet(db, user_id, on=True, source=source, now=FROZEN_NOW, until=until)  # type: ignore[arg-type]
        db.commit()


# ------------------------------------------------------------------- the flags
@pytest.mark.parametrize("off", ["quiet_mode", "suppression_hook"])
def test_flags_gate_starting_not_ending(
    app: FastAPI, client: TestClient, headers: Headers, off: str
) -> None:
    set_flag(app, "suppression_hook", off != "suppression_hook")
    set_flag(app, "quiet_mode", off != "quiet_mode")
    # ``requires``: quiet_mode reads as off while the hook is off, so clients make no call.
    assert client.get("/v1/flags").json()["flags"]["quiet_mode"] is False
    disabled = {
        "code": "feature_disabled",
        "message": "This feature is not available",
        "details": {"flag": "quiet_mode"},
    }
    for response in (
        client.get(PATH, headers=headers),
        client.put(PATH, json={"on": True}, headers=headers),
    ):
        assert response.status_code == 404
        assert response.json()["error"] == disabled
    assert _rows(app) == 0
    # Ending with nothing stored: 200, and no row is created.
    ended = client.put(PATH, json={"on": False}, headers=headers)
    assert ended.status_code == 200 and ended.json() == OFF
    assert _rows(app) == 0
    # A break stored earlier can still be ended while the flag reads as off.
    user_id = _uid(client, headers)
    _server_quiet(app, user_id, source="user")
    ended = client.put(PATH, json={"on": False}, headers=headers)
    assert ended.status_code == 200 and ended.json() == OFF
    row = _row(app, user_id)
    assert row is not None and row.quiet_user_on is False


def test_the_flag_reads_on_only_with_the_hook(app: FastAPI, client: TestClient) -> None:
    assert client.get("/v1/flags").json()["flags"]["quiet_mode"] is False  # default off
    set_flag(app, "quiet_mode", True)
    assert client.get("/v1/flags").json()["flags"]["quiet_mode"] is False
    set_flag(app, "suppression_hook", True)
    assert client.get("/v1/flags").json()["flags"]["quiet_mode"] is True


def test_the_admin_list_says_why_the_flag_reads_off(admin_client: TestClient) -> None:
    admin = admin_headers(admin_client)
    set_flag_by_route(admin_client, admin, "quiet_mode", True)
    listed = {
        f["key"]: f for f in admin_client.get("/v1/admin/flags", headers=admin).json()["items"]
    }
    assert listed["quiet_mode"]["enabled"] is True  # its own stored state
    assert listed["quiet_mode"]["reads_off_because"] == "Reads as off: needs suppression_hook"


# ---------------------------------------------------------------- the two slots
def test_put_starts_and_ends_only_the_users_own_break(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    user_id = _uid(on, headers)
    assert on.get(PATH, headers=headers).json() == OFF
    assert _rows(app) == 0, "a read writes nothing"

    started = on.put(PATH, json={"on": True}, headers=headers)
    assert started.status_code == 200
    expected_on = {
        "on": True,
        "source": "user",
        "since": _iso(FROZEN_NOW),
        "until": None,
        "own_break": True,
        "plan_break": False,
    }
    assert started.json() == expected_on
    row = _row(app, user_id)
    assert row is not None
    version = row.version
    assert (row.quiet_user_on, row.quiet_user_until, row.quiet_plan_on) == (True, None, False)

    # Starting again while it runs changes nothing: same start, same version.
    again = on.put(PATH, json={"on": True}, headers=headers)
    assert again.json() == expected_on
    row = _row(app, user_id)
    assert row is not None and row.version == version
    assert on.get(PATH, headers=headers).json() == expected_on

    ended = on.put(PATH, json={"on": False}, headers=headers)
    assert ended.json() == OFF
    row = _row(app, user_id)
    assert row is not None and row.version == version + 1
    again = on.put(PATH, json={"on": False}, headers=headers)
    assert again.json() == OFF
    row = _row(app, user_id)
    assert row is not None and row.version == version + 1, "an end with nothing on writes nothing"

    # A plan's quiet survives the user's end and cannot be ended here.
    plan_end = FROZEN_NOW + timedelta(days=5)
    with app.state.session_factory() as db:
        profile.set_quiet(db, user_id, on=False, source="user", now=FROZEN_NOW)
        profile.set_quiet(db, user_id, on=True, source="plan", now=FROZEN_NOW, until=plan_end)
        db.commit()
    plan_only = {
        "on": True,
        "source": "plan",
        "since": _iso(FROZEN_NOW),
        "until": _iso(plan_end),
        "own_break": False,
        "plan_break": True,
    }
    assert on.get(PATH, headers=headers).json() == plan_only
    assert on.put(PATH, json={"on": False}, headers=headers).json() == plan_only
    both = on.put(PATH, json={"on": True}, headers=headers).json()
    # P0.4's rule: "user" when both are in effect; the user's break has no end.
    assert both == {**plan_only, "source": "user", "until": None, "own_break": True}
    assert on.put(PATH, json={"on": False}, headers=headers).json() == plan_only
    row = _row(app, user_id)
    assert row is not None and row.quiet_plan_on is True and row.quiet_plan_until == plan_end


def test_one_user_never_changes_another_users_break(
    app: FastAPI, on: TestClient, headers: Headers, other_headers: Headers
) -> None:
    other_id = _uid(on, other_headers)
    _server_quiet(app, other_id, source="user")
    assert on.put(PATH, json={"on": True}, headers=headers).status_code == 200
    assert on.put(PATH, json={"on": False}, headers=headers).status_code == 200
    row = _row(app, other_id)
    assert row is not None and row.quiet_user_on is True
    assert on.get(PATH, headers=other_headers).json()["own_break"] is True


def test_an_ended_timed_break_reads_off(app: FastAPI, on: TestClient, headers: Headers) -> None:
    """A user slot with an end that has passed (only server code can write one) is off, and
    starting again gives a new start and no end."""
    user_id = _uid(on, headers)
    with app.state.session_factory() as db:
        profile.set_quiet(
            db,
            user_id,
            on=True,
            source="user",
            now=FROZEN_NOW - timedelta(hours=2),
            until=FROZEN_NOW - timedelta(hours=1),
        )
        db.commit()
    assert on.get(PATH, headers=headers).json() == OFF
    started = on.put(PATH, json={"on": True}, headers=headers).json()
    assert started["since"] == _iso(FROZEN_NOW) and started["until"] is None


# ------------------------------------------------------------------ no audit row
def test_quiet_routes_write_no_audit_row(app: FastAPI, on: TestClient, headers: Headers) -> None:
    for body in ({"on": True}, {"on": True}, {"on": False}, {"on": False}, {"on": True}):
        before = _audits(app)
        assert on.put(PATH, json=body, headers=headers).status_code == 200
        assert on.get(PATH, headers=headers).status_code == 200
        assert _audits(app) == before, body


# ------------------------------------------------------------------- the body
@pytest.mark.parametrize(
    "body",
    [{}, {"on": "yes"}, {"on": 1}, {"on": None}, {"on": "true"}, {"on": True, "until": "x"}],
    ids=["empty", "yes", "one", "null", "string-true", "extra-key"],
)
def test_body_is_strict(app: FastAPI, on: TestClient, headers: Headers, body: Any) -> None:
    response = on.put(PATH, json=body, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert _rows(app) == 0
    assert on.get(PATH, headers=headers).json() == OFF


# ---------------------------------------------------------------- entitlements
def _dependency_modules(dependant: Dependant) -> Iterator[str]:
    for sub in dependant.dependencies:
        if sub.call is not None:
            yield str(getattr(sub.call, "__module__", ""))
        yield from _dependency_modules(sub)


def test_quiet_mode_is_free_on_every_plan(make_app: AppFactory) -> None:
    """A safety feature: no entitlement key, no plan check, also once plans are enforced."""
    assert "quiet_mode" not in entitlements_catalog.CATALOG
    app = make_app(admin_emails="boss@example.test")
    by_operation = {
        route.operation_id: set(_dependency_modules(route.dependant))
        for route in _flat(app.routes)
        if getattr(route, "dependant", None) is not None
    }
    # The walk sees an entitlement check where there is one.
    assert any(m.startswith("oddvex_api.entitlements") for m in by_operation["get_entitlements"])
    for operation in ("get_quiet_mode", "set_quiet_mode"):
        modules = by_operation[operation]
        assert "oddvex_api.deps" in modules, operation
        assert not any(m.startswith("oddvex_api.entitlements") for m in modules), modules
    with TestClient(app) as client:
        admin = admin_headers(client, "boss@example.test")
        set_flag_by_route(client, admin, "suppression_hook", True)
        set_flag_by_route(client, admin, "quiet_mode", True)
        set_flag_by_route(client, admin, "premium_gating", True)
        free = auth_headers(client, "free@example.test")
        assert client.get("/v1/me", headers=free).json()["plan"] == "free"
        assert client.get(PATH, headers=free).status_code == 200
        assert client.put(PATH, json={"on": True}, headers=free).json()["on"] is True
        assert client.put(PATH, json={"on": False}, headers=free).json()["on"] is False


# ----------------------------------------------------------------------- tokens
def test_token_required(on: TestClient) -> None:
    for method, body in (("GET", None), ("PUT", {"on": True}), ("PUT", {"on": False})):
        response = on.request(method, PATH, json=body)
        assert response.status_code == 401, (method, body)
        assert response.json()["error"]["code"] == "not_authenticated"
        forged = on.request(method, PATH, json=body, headers={"Authorization": "Bearer x.y.z"})
        assert forged.status_code == 401, (method, body)


def test_a_suspended_account_is_refused_on_both_routes(make_app: AppFactory) -> None:
    app = make_app(admin_emails="boss@example.test")
    with TestClient(app) as client:
        admin = admin_headers(client, "boss@example.test")
        set_flag_by_route(client, admin, "suppression_hook", True)
        set_flag_by_route(client, admin, "quiet_mode", True)
        account = auth_headers(client, "held@example.test")
        user_id = _uid(client, account)
        suspended = client.post(
            f"/v1/admin/users/{user_id}/suspend", json={"reason": "review"}, headers=admin
        )
        assert suspended.status_code == 200, suspended.text
        for method, body in (("GET", None), ("PUT", {"on": True}), ("PUT", {"on": False})):
            response = client.request(method, PATH, json=body, headers=account)
            assert response.status_code == 401, (method, body)
            assert response.json()["error"]["code"] == "account_suspended", (method, body)
    assert _rows(app) == 0


def test_a_deleted_account_gets_401(
    app: FastAPI, on: TestClient, headers: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The account deleted while the request runs: the writer finds no owner.
    def gone(*args: Any, **kwargs: Any) -> Any:
        raise profile.ProfileOwnerMissing("gone")

    monkeypatch.setattr(quiet_router.profile, "set_quiet", gone)
    for body in ({"on": True}, {"on": False}):
        response = on.put(PATH, json=body, headers=headers)
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "invalid_token"
        assert response.headers["WWW-Authenticate"] == "Bearer"
    monkeypatch.undo()
    assert _rows(app) == 0
    # The account deleted before the request: the token no longer names a user.
    deleted = on.request(
        "DELETE", "/v1/me", json={"password": "correct-horse-battery"}, headers=headers
    )
    assert deleted.status_code in (200, 204), deleted.text
    for method, body in (("GET", None), ("PUT", {"on": True}), ("PUT", {"on": False})):
        assert on.request(method, PATH, json=body, headers=headers).status_code == 401


# ------------------------------------------------------------------ rate limit
def test_start_is_not_limited_and_end_is(make_app: AppFactory) -> None:
    """Starting has its own bucket, so spent bet and sync writes never refuse a break."""
    app = make_app(rate_limit_enabled=True, rate_limit_user_writes_per_minute=3)
    with TestClient(app) as client:
        set_flag(app, "suppression_hook", True)
        set_flag(app, "quiet_mode", True)
        headers = auth_headers(client)
        for _ in range(3):  # the shared writes bucket is spent
            assert client.put(PATH, json={"on": False}, headers=headers).status_code == 200
        for _ in range(3):  # starting still works, again and again
            started = client.put(PATH, json={"on": True}, headers=headers)
            assert started.status_code == 200 and started.json()["own_break"] is True
        refused = client.put(PATH, json={"on": False}, headers=headers)
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "rate_limited"
        assert int(refused.headers["Retry-After"]) >= 1
        # The refused end changed nothing.
        assert client.get(PATH, headers=headers).json()["own_break"] is True


def test_starts_have_their_own_generous_bound(make_app: AppFactory) -> None:
    """Repeated starts are bounded per user (each takes the ``users`` row lock), in a bucket
    of their own: the bound refuses only starts, never an end or another user's start."""
    app = make_app(rate_limit_enabled=True, rate_limit_quiet_starts_per_minute=2)
    with TestClient(app) as client:
        set_flag(app, "suppression_hook", True)
        set_flag(app, "quiet_mode", True)
        headers = auth_headers(client)
        other = auth_headers(client, "grace@example.test")
        for _ in range(2):
            assert client.put(PATH, json={"on": True}, headers=headers).status_code == 200
        refused = client.put(PATH, json={"on": True}, headers=headers)
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "rate_limited"
        assert int(refused.headers["Retry-After"]) >= 1
        # The break the earlier starts made is still on, and ending it is not refused.
        assert client.get(PATH, headers=headers).json()["own_break"] is True
        assert client.put(PATH, json={"on": False}, headers=headers).status_code == 200
        # Another user's bucket is their own.
        assert client.put(PATH, json={"on": True}, headers=other).status_code == 200
        # The default is generous: 30 a minute.
        assert Settings.model_fields["rate_limit_quiet_starts_per_minute"].default == 30
