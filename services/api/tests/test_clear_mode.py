"""F08 Clear Mode: the ``clear`` display mode of the profile (P0.4), behind the
``clear_mode`` flag and the ``clear_mode`` entitlement (free on every plan).

One function decides whether Clear Mode is allowed (``profile/display.py``); the three
profile routes consult it only when the value involved is ``clear``. These tests pin
what the flag off means (the behaviour before F08, byte for byte where a response is
refused), that a standard profile costs no extra query, that a ``PATCH clear`` reads the
flag and the entitlements once, and that an entitlement "no" switches Clear Mode off in
every route. Synthetic accounts and sportsbooks only; nothing reads a clock.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.pool import QueuePool

from oddvex_api.db import AuditLog, ProfileSettings, make_session_factory
from oddvex_api.entitlements import catalog as entitlement_catalog
from oddvex_api.flags import service as flags
from oddvex_api.flags.catalog import KNOWN_FLAGS
from oddvex_api.profile import router as profile_router
from oddvex_api.profile.catalog import (
    CLEAR_MODE,
    CLEAR_MODE_FEATURE,
    CLEAR_MODE_FLAG,
    DISPLAY_MODES,
)

from .profile_support import enable_profile

Headers = dict[str, str]

# The 422 bodies ``main`` (20f03ac, before F08) answered, captured from a running
# application before any change. With the flag off the answer must stay these bytes.
GOLDEN_FLAG_OFF_CLEAR: dict[str, Any] = {
    "error": {
        "code": "validation_error",
        "message": "Request validation failed",
        "details": [
            {
                "loc": ["body", "display_mode"],
                "message": "Input should be 'standard'",
                "type": "literal_error",
            }
        ],
    }
}
#: ``{"display_mode": "clear", "books_held": ["nope"]}``: the validation error, not
#: ``unknown_sportsbook``, so the Clear check must run before the books are validated.
GOLDEN_FLAG_OFF_CLEAR_AND_UNKNOWN_BOOK = GOLDEN_FLAG_OFF_CLEAR

#: Every refusal in this file was captured from ``main`` (20f03ac, before F08) with the
#: same bodies: status, headers (less the date and request id) and JSON. With the flag off
#: each body must get these bytes. It covers each way the two schemas can differ: a bad
#: ``display_mode`` (its message names the modes), and ``clear`` sent with another bad
#: field (before F08 both errors were listed, in the schema's order).
MAIN_REFUSALS: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "clear_mode_data" / "flag_off_refusals_main.json").read_text(
        encoding="utf-8"
    )
)["answers"]
_VOLATILE_HEADERS = frozenset({"date", "x-request-id"})

#: Statements ``main`` issued for a user whose stored mode is ``standard``, with the
#: ``profile_settings`` flag on (counted on 20f03ac with the listener below):
#: GET /v1/me/profile: the flag, the user, the profile row.
#: PATCH {"unit_size"}: the flag, the user, the lock, the row, the UPDATE, the row
#: again, the audit INSERT.
#: F06 (Dollar View, merged before F08) adds one ``dollar_view`` flag read to every GET and
#: PATCH of the profile, refused ones included (``DOLLAR_VIEW_READ``), so main before F08
#: issues one more statement on each.
DOLLAR_VIEW_READ = 1
MAIN_STATEMENTS = {"get": 3 + DOLLAR_VIEW_READ, "patch_unit_size": 7 + DOLLAR_VIEW_READ}


@pytest.fixture
def on(app: FastAPI, client: TestClient) -> TestClient:
    """Profile settings and Clear Mode both on."""
    enable_profile(app)
    set_clear(app, True)
    return client


def set_clear(app: FastAPI, enabled: bool) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, CLEAR_MODE_FLAG, enabled)
        db.commit()


def set_gating(app: FastAPI, enabled: bool) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, "premium_gating", enabled)
        db.commit()


def audits(app: FastAPI) -> list[AuditLog]:
    with app.state.session_factory() as db:
        return list(
            db.scalars(
                select(AuditLog)
                .where(AuditLog.action == "profile.update")
                .order_by(AuditLog.created_at, AuditLog.id)
            )
        )


def rows(app: FastAPI) -> int:
    with app.state.session_factory() as db:
        return db.scalar(select(func.count()).select_from(ProfileSettings)) or 0


@contextmanager
def statements(app: FastAPI) -> Iterator[list[str]]:
    seen: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        seen.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(app.state.engine, "before_cursor_execute", record)


@contextmanager
def one_connection(app: FastAPI) -> Iterator[None]:
    """The application on a pool of exactly one connection, with a short wait for it.

    A request that needs a second connection while it holds the first (a nested session)
    waits ``pool_timeout`` and fails with a 500, where the default pool (5 + 10) hides it
    until fifteen such requests run at once. Same database (SQLite file or PostgreSQL)."""
    url = app.state.engine.url
    options: dict[str, Any] = {
        "poolclass": QueuePool,
        "pool_size": 1,
        "max_overflow": 0,
        "pool_timeout": 0.5,
    }
    if url.get_backend_name() == "sqlite":
        options["connect_args"] = {"check_same_thread": False}
    narrow = create_engine(url, **options)
    saved = app.state.engine, app.state.session_factory
    app.state.engine, app.state.session_factory = narrow, make_session_factory(narrow)
    try:
        yield
    finally:
        app.state.engine, app.state.session_factory = saved
        narrow.dispose()


def refusals_that_differ(client: TestClient, headers: Headers) -> list[Any]:
    """Each captured body sent again; the ones whose status, headers or bytes differ."""
    differ = []
    for golden in MAIN_REFUSALS:
        answer = client.patch("/v1/me/profile", json=golden["body"], headers=headers)
        got_headers = {k: v for k, v in answer.headers.items() if k not in _VOLATILE_HEADERS}
        expected = json.dumps(
            golden["json"], ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        if (answer.status_code, got_headers, answer.content) != (
            golden["status"],
            golden["headers"],
            expected,
        ):
            differ.append((golden["body"], answer.status_code, answer.text))
    return differ


def flag_reads(seen: list[str]) -> int:
    return sum(1 for s in seen if s.lstrip().upper().startswith("SELECT") and "feature_flags" in s)


def grant_reads(seen: list[str]) -> int:
    return sum(1 for s in seen if "entitlement_grants" in s)


# ------------------------------------------------------------------ catalogs
def test_the_mode_flag_and_feature_are_registered() -> None:
    assert DISPLAY_MODES == ("standard", "clear")
    assert CLEAR_MODE == "clear"
    assert CLEAR_MODE_FLAG == CLEAR_MODE_FEATURE == "clear_mode"
    assert KNOWN_FLAGS[CLEAR_MODE_FLAG].default is False
    assert CLEAR_MODE_FEATURE in entitlement_catalog.CATALOG


def test_clear_mode_is_free_on_every_plan(app: FastAPI, on: TestClient, headers: Headers) -> None:
    spec = entitlement_catalog.CATALOG[CLEAR_MODE_FEATURE]
    assert spec.free.enabled and spec.premium.enabled and spec.pro.enabled
    set_gating(app, True)
    assert on.get("/v1/me", headers=headers).json()["plan"] == "free"
    answer = on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert answer.status_code == 200, answer.text
    assert answer.json()["display_mode"] == "clear"
    document = on.get("/v1/me/entitlements", headers=headers).json()
    assert document["preview"] is False
    assert document["features"]["clear_mode"] == {"enabled": True, "limit": None}


# ----------------------------------------------------------------- flag on
def test_clear_mode_persists_and_reads_back(app: FastAPI, on: TestClient, headers: Headers) -> None:
    options = on.get("/v1/me/profile/options", headers=headers).json()
    assert options["display_modes"] == ["standard", "clear"]
    answer = on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert answer.status_code == 200, answer.text
    assert answer.json()["display_mode"] == "clear" and answer.json()["version"] == 1
    assert on.get("/v1/me/profile", headers=headers).json() == answer.json()
    back = on.patch("/v1/me/profile", json={"display_mode": "standard"}, headers=headers)
    assert back.json()["display_mode"] == "standard" and back.json()["version"] == 2


def test_display_mode_writes_audit_names_only_and_noop_writes_nothing(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    # Sending the default to a user with no row creates nothing.
    same = on.patch("/v1/me/profile", json={"display_mode": "standard"}, headers=headers)
    assert same.status_code == 200 and same.json()["version"] == 0
    assert rows(app) == 0 and audits(app) == []
    on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    again = on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert again.json()["version"] == 1
    logged = audits(app)
    assert len(logged) == 1
    assert logged[0].details == {"fields": ["display_mode"]}
    assert "clear" not in str(logged[0].details)


# ---------------------------------------------------------------- flag off
def test_flag_off_is_the_behaviour_before(
    app: FastAPI, client: TestClient, headers: Headers
) -> None:
    enable_profile(app)
    # Off by default.
    assert client.get("/v1/me/profile/options", headers=headers).json()["display_modes"] == [
        "standard"
    ]
    refused = client.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert refused.status_code == 422
    assert refused.json() == GOLDEN_FLAG_OFF_CLEAR
    with_book = client.patch(
        "/v1/me/profile",
        json={"display_mode": "clear", "books_held": ["nope"]},
        headers=headers,
    )
    assert with_book.status_code == 422
    assert with_book.json() == GOLDEN_FLAG_OFF_CLEAR_AND_UNKNOWN_BOOK
    assert rows(app) == 0 and audits(app) == []

    # A clear stored while the flag was on reads standard at the same version once off.
    set_clear(app, True)
    stored = client.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert stored.json()["display_mode"] == "clear"
    set_clear(app, False)
    seen = client.get("/v1/me/profile", headers=headers).json()
    assert seen["display_mode"] == "standard" and seen["version"] == stored.json()["version"]
    # The export is the stored row, whatever the flag says (P0.4's rule).
    assert (
        client.get("/v1/me/export", headers=headers).json()["profile_settings"]["display_mode"]
        == "clear"
    )
    # Another field's answer also reads standard.
    other = client.patch("/v1/me/profile", json={"unit_size": 10.0}, headers=headers)
    assert other.status_code == 200 and other.json()["display_mode"] == "standard"
    # Sending standard is how a user leaves a stored clear while the flag is off.
    left = client.patch("/v1/me/profile", json={"display_mode": "standard"}, headers=headers)
    assert left.status_code == 200
    assert left.json()["version"] == other.json()["version"] + 1
    assert (
        client.get("/v1/me/export", headers=headers).json()["profile_settings"]["display_mode"]
        == "standard"
    )


def test_flag_off_every_refusal_is_the_bytes_before(
    app: FastAPI, client: TestClient, headers: Headers
) -> None:
    enable_profile(app)
    assert len(MAIN_REFUSALS) >= 19
    assert refusals_that_differ(client, headers) == []
    assert rows(app) == 0 and audits(app) == []


#: F06 x F08: refusals of bodies that name both ``display_mode`` and F06's ``dollar_view``,
#: captured from main before F08 (e722086, F01 to F07 merged) with the ``dollar_view`` flag
#: on and off. With the ``clear_mode`` flag off each must get the same bytes: while the
#: ``dollar_view`` flag is on the key is a field of the body before F08, not an unknown one.
DOLLAR_VIEW_REFUSALS: list[dict[str, Any]] = json.loads(
    (
        Path(__file__).parent / "clear_mode_data" / "flag_off_refusals_with_dollar_view.json"
    ).read_text(encoding="utf-8")
)["answers"]


def test_flag_off_refusals_with_dollar_view_are_the_bytes_before(
    app: FastAPI, client: TestClient, headers: Headers
) -> None:
    enable_profile(app)
    assert {a["dollar_view_flag"] for a in DOLLAR_VIEW_REFUSALS} == {True, False}
    differ = []
    for golden in DOLLAR_VIEW_REFUSALS:
        with app.state.session_factory() as db:
            flags.set_flag(db, "dollar_view", golden["dollar_view_flag"])
            db.commit()
        answer = client.patch("/v1/me/profile", json=golden["body"], headers=headers)
        expected = json.dumps(
            golden["json"], ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        if (answer.status_code, answer.content) != (golden["status"], expected):
            differ.append((golden["dollar_view_flag"], golden["body"], answer.text))
    assert differ == []
    assert rows(app) == 0 and audits(app) == []


def test_every_profile_request_holds_one_connection_at_most(
    app: FastAPI, client: TestClient, headers: Headers
) -> None:
    """A refusal is answered on the request's own session, never a second pooled one: on
    a pool of one connection every profile route still answers, flag off and on."""
    enable_profile(app)
    with one_connection(app):
        # Flag off: main's bytes, for every captured body.
        assert refusals_that_differ(client, headers) == []
        set_clear(app, True)
        refused = client.patch("/v1/me/profile", json={"display_mode": "dark"}, headers=headers)
        assert refused.status_code == 422, refused.text
        assert refused.json()["error"]["details"][0]["message"] == (
            "Input should be 'standard' or 'clear'"
        )
        stored = client.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
        assert stored.status_code == 200 and stored.json()["display_mode"] == "clear"
        assert client.get("/v1/me/profile", headers=headers).json()["display_mode"] == "clear"
        options = client.get("/v1/me/profile/options", headers=headers)
        assert options.json()["display_modes"] == ["standard", "clear"]
        set_clear(app, False)
        off = client.patch("/v1/me/profile", json={"display_mode": "dark"}, headers=headers)
        # "dark" gets the same message as "clear" before F08: the one mode is named.
        assert off.status_code == 422 and off.json() == GOLDEN_FLAG_OFF_CLEAR


def test_flag_on_a_refusal_names_both_modes_and_reads_the_flag_once(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    bad = {"loc": ["body", "display_mode"], "type": "literal_error"}
    with statements(app) as seen:
        refused = on.patch("/v1/me/profile", json={"display_mode": "Clear"}, headers=headers)
    assert refused.status_code == 422
    assert refused.json()["error"]["details"] == [
        {**bad, "message": "Input should be 'standard' or 'clear'"}
    ]
    # profile_settings and F06's dollar_view, then the clear_mode flag once to learn the
    # refusal stands.
    assert flag_reads(seen) == 1 + DOLLAR_VIEW_READ + 1, seen
    mixed = on.patch(
        "/v1/me/profile", json={"display_mode": "clear", "unit_size": -1}, headers=headers
    )
    assert [d["loc"] for d in mixed.json()["error"]["details"]] == [["body", "unit_size"]]
    # A refused body that does not name display_mode is not looked at again.
    with statements(app) as seen:
        other = on.patch("/v1/me/profile", json={"unit_size": -1}, headers=headers)
    assert other.status_code == 422 and flag_reads(seen) == 1 + DOLLAR_VIEW_READ, seen


def test_only_a_refusal_naming_display_mode_is_looked_at_again(
    app: FastAPI, on: TestClient, headers: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any other refusal is raised as FastAPI made it, without a thread-pool hop."""
    calls: list[str] = []
    real = profile_router.errors_before_clear

    def spy(request: Any, exc: Any) -> Any:
        calls.append(request.method)
        return real(request, exc)

    monkeypatch.setattr(profile_router, "errors_before_clear", spy)
    assert on.patch("/v1/me/profile", json={"unit_size": -1}, headers=headers).status_code == 422
    assert on.patch("/v1/me/profile", json=["display_mode"], headers=headers).status_code == 422
    assert calls == []
    assert on.patch("/v1/me/profile", json={"display_mode": 1}, headers=headers).status_code == 422
    assert calls == ["PATCH"]


def test_a_standard_profile_costs_no_extra_query(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    on.patch("/v1/me/profile", json={"unit_size": 10.0}, headers=headers)
    with statements(app) as seen:
        assert on.get("/v1/me/profile", headers=headers).status_code == 200
    assert len(seen) == MAIN_STATEMENTS["get"], seen
    with statements(app) as seen:
        answer = on.patch("/v1/me/profile", json={"unit_size": 11.0}, headers=headers)
    assert answer.status_code == 200
    assert len(seen) == MAIN_STATEMENTS["patch_unit_size"], seen


def test_patch_clear_reads_flag_and_entitlements_once(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, "entitlement_keys", True)
        db.commit()
    with statements(app) as seen:
        answer = on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert answer.status_code == 200 and answer.json()["display_mode"] == "clear"
    # The route's own profile_settings and F06's dollar_view reads, then one answer for
    # the request: the clear_mode flag, premium_gating, entitlement_keys, and the grants.
    assert flag_reads(seen) == 1 + DOLLAR_VIEW_READ + 3, seen
    assert grant_reads(seen) == 1, seen
    with statements(app) as seen:
        assert on.get("/v1/me/profile", headers=headers).json()["display_mode"] == "clear"
    assert flag_reads(seen) == 1 + DOLLAR_VIEW_READ + 3 and grant_reads(seen) == 1, seen


def test_an_entitlement_no_switches_clear_mode_off(
    app: FastAPI, on: TestClient, headers: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert stored.json()["display_mode"] == "clear"
    nobody = entitlement_catalog.NOT_INCLUDED
    monkeypatch.setitem(
        entitlement_catalog.CATALOG,
        CLEAR_MODE_FEATURE,
        entitlement_catalog.Feature(free=nobody, premium=nobody, pro=nobody),
    )
    refused = on.patch("/v1/me/profile", json={"display_mode": "clear"}, headers=headers)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "plan_required"
    assert refused.json()["error"]["details"]["feature"] == "clear_mode"
    seen = on.get("/v1/me/profile", headers=headers).json()
    assert seen["display_mode"] == "standard" and seen["version"] == stored.json()["version"]
    options = on.get("/v1/me/profile/options", headers=headers).json()
    assert options["display_modes"] == ["standard"]
    # Leaving is always allowed.
    left = on.patch("/v1/me/profile", json={"display_mode": "standard"}, headers=headers)
    assert left.status_code == 200


def test_clear_is_checked_only_when_clear_is_involved(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    """Options always asks (one answer); a standard GET or PATCH never does."""
    with statements(app) as seen:
        on.get("/v1/me/profile/options", headers=headers)
    assert flag_reads(seen) == 1 + 3, seen  # profile_settings, then clear_mode + 2
    set_clear(app, False)
    with statements(app) as seen:
        on.get("/v1/me/profile/options", headers=headers)
    assert flag_reads(seen) == 1 + 1, seen  # off: the entitlements are never read
