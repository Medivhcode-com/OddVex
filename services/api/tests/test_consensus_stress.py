"""F09 Consensus Stress Test (MED-86): ``GET /v1/value?stress=true``.

The two "Done when" lines first, then the guards. Every provider clock is ``FROZEN_NOW`` or
``LATER_NOW``; nothing reads the wall clock or sleeps. Every test that changes the
provider's quotes clears the 10 s value cache right after, as ``test_api_value.py`` does.
"""

from __future__ import annotations

import ast
import dataclasses
import json
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from oddvex_api.providers import OddsSnapshot

from .conftest import ADMIN_EMAIL, PASSWORD, AppFactory, admin_headers, auth_headers
from .fakes import ControlledProvider, Quote, moneyline
from .provenance_support import (
    BASELINE_CASES,
    EVENT_UPCOMING,
    LATER_NOW,
    STATEMENTS_PATH,
    baseline_path,
    case_clients,
)
from .suppression_support import enable_hook, make_quiet, set_flag

ROOT = Path(__file__).resolve().parents[3]
FEATURE_DOC = ROOT / "docs" / "features" / "f09.md"
METHODOLOGY = ROOT / "services" / "api" / "docs" / "QUANT_METHODOLOGY.md"
SRC = ROOT / "services" / "api" / "src" / "oddvex_api"

FLAG = "consensus_stress"
ORDER = ["northline", "cardinal", "summit", "kestrel", "blueharbor"]
AGES = [60, 120, 180, 240, 300]

_NL: Quote = ("northline", "open", 60.0, moneyline(150, -190))
#: 1,200 s old: stale (threshold 900 s), so in neither the group nor the list.
_STALE: Quote = ("oldmill", "open", 1200.0, moneyline(160, -200))


def _q(book: str, age: float, home: int, away: int) -> Quote:
    return (book, "open", age, moneyline(home, away))


FIXTURES: dict[str, list[Quote]] = {
    "DRIVER": [
        _NL,
        _q("cardinal", 120, 145, -185),
        _q("summit", 180, 140, -180),
        _q("kestrel", 240, 142, -182),
        _q("blueharbor", 300, 100, -120),
        _STALE,
    ],
    "OUTLIER": [
        _NL,
        _q("cardinal", 120, 115, -135),
        _q("summit", 180, 118, -140),
        _q("kestrel", 240, 112, -132),
        _q("blueharbor", 300, 120, -142),
        _STALE,
    ],
    "ROBUST": [
        _NL,
        _q("cardinal", 120, 146, -182),
        _q("summit", 180, 118, -140),
        _q("kestrel", 240, 112, -132),
        _q("blueharbor", 300, 120, -142),
        _STALE,
    ],
}
FIXTURES["THIN"] = [q for q in FIXTURES["ROBUST"] if q[0] != "blueharbor"]
FIXTURES["TWO"] = [
    _NL,
    _q("cardinal", 120, 115, -135),
    _q("summit", 180, 118, -140),
    _STALE,
]


# ------------------------------------------------------------------- fixtures
@pytest.fixture
def world() -> ControlledProvider:
    return ControlledProvider()


@pytest.fixture
def app(make_app: AppFactory, world: ControlledProvider) -> FastAPI:
    return make_app(provider=world, admin_emails=ADMIN_EMAIL)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def put(client: TestClient, world: ControlledProvider, name: str) -> None:
    world.set_odds(EVENT_UPCOMING, "moneyline", FIXTURES[name])
    client.app.state.cache.clear()  # type: ignore[attr-defined]


def screen(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get("/v1/value", params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def home_row(client: TestClient, **params: Any) -> dict[str, Any] | None:
    found = [
        row
        for row in screen(client, market="moneyline", **params)["rows"]
        if row["event"]["id"] == EVENT_UPCOMING and row["outcome_key"] == "home"
    ]
    assert len(found) <= 1
    return found[0] if found else None


def stress_of(client: TestClient, **params: Any) -> dict[str, Any]:
    row = home_row(client, stress="true", **params)
    assert row is not None
    assert "stress" in row, row
    return row["stress"]  # type: ignore[no-any-return]


# ===================================================== "Done when", line 1
def test_fragile_fires_when_one_book_drives_the_value(
    client: TestClient, world: ControlledProvider, app: FastAPI
) -> None:
    """The fragile flag fires on a fixture where one book drives the value: a consensus
    book (DRIVER) or the best book (OUTLIER); it does not fire when no single book does
    (ROBUST)."""
    set_flag(app, FLAG, True)

    put(client, world, "DRIVER")
    stress = stress_of(client)
    assert stress["fragile"] is True and stress["one_book_erases"] is True
    assert stress["thin_coverage"] is False
    assert [b["sportsbook"]["key"] for b in stress["books"]] == ORDER
    assert [b["age_seconds"] for b in stress["books"]] == AGES
    erasing = [b for b in stress["books"] if b["erases"]]
    assert len(erasing) == 1
    (book,) = erasing
    assert book["sportsbook"]["key"] == "blueharbor" and book["role"] == "consensus"
    assert book["consensus_without"] == 0.389883 and book["edge_without"] == -0.025291
    assert book["no_vig_probability"] == 0.478261

    put(client, world, "OUTLIER")
    stress = stress_of(client)
    assert stress["fragile"] is True and stress["one_book_erases"] is True
    assert stress["thin_coverage"] is False
    assert [b["sportsbook"]["key"] for b in stress["books"]] == ORDER
    assert [b["age_seconds"] for b in stress["books"]] == AGES
    erasing = [b for b in stress["books"] if b["erases"]]
    assert len(erasing) == 1
    (book,) = erasing
    assert book["sportsbook"]["key"] == "northline" and book["role"] == "best"
    assert book["best_book_without_key"] == "blueharbor"
    assert book["consensus_without"] == 0.446959 and book["edge_without"] == -0.016689

    put(client, world, "ROBUST")
    stress = stress_of(client)
    assert stress["fragile"] is False and stress["one_book_erases"] is False
    assert stress["thin_coverage"] is False
    assert not any(b["erases"] for b in stress["books"])
    assert [b["sportsbook"]["key"] for b in stress["books"]] == ORDER
    assert [b["age_seconds"] for b in stress["books"]] == AGES


# ===================================================== "Done when", line 2
def test_thresholds_are_documented_constants(
    client: TestClient,
    world: ControlledProvider,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """... and the thresholds are documented constants: module constants that every
    decision reads, written as literal lines in the feature document and the methodology."""
    from oddvex_api.quant import value

    assert value.STRESS_THIN_BELOW_BOOKS == 4
    assert value.LISTED_EDGE_ABOVE == 0.0
    for document in (FEATURE_DOC, METHODOLOGY):
        text = document.read_text()
        assert "STRESS_THIN_BELOW_BOOKS = 4" in text, document
        assert "LISTED_EDGE_ABOVE = 0.0" in text, document

    set_flag(app, FLAG, True)
    world.set_odds(EVENT_UPCOMING, "moneyline", FIXTURES["ROBUST"])
    rows = screen(client, stress="true")["rows"]
    assert rows and all(row["stress"]["coverage_min_books"] == 4 for row in rows)

    monkeypatch.setattr(value, "STRESS_THIN_BELOW_BOOKS", 5)
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    stress = stress_of(client)
    assert stress["thin_coverage"] is True and stress["fragile"] is True
    assert stress["coverage_min_books"] == 5

    monkeypatch.setattr(value, "STRESS_THIN_BELOW_BOOKS", 4)
    monkeypatch.setattr(value, "LISTED_EDGE_ABOVE", 0.07)
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    row = home_row(client, stress="true")
    assert row is not None and row["edge"] == 0.072769  # still listed: above 0.07
    erasing = [b["sportsbook"]["key"] for b in row["stress"]["books"] if b["erases"]]
    assert erasing == ["summit", "kestrel", "blueharbor"]
    # Listing and erasing move together: the screen without summit no longer lists it.
    world.drop(EVENT_UPCOMING, "moneyline", "summit")
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    assert home_row(client) is None


# ================================================================== the guards
def test_thin_coverage_is_fragile(
    client: TestClient, world: ControlledProvider, app: FastAPI
) -> None:
    set_flag(app, FLAG, True)
    put(client, world, "THIN")
    stress = stress_of(client)
    assert stress["thin_coverage"] is True and stress["one_book_erases"] is False
    assert stress["fragile"] is True
    assert [b["sportsbook"]["key"] for b in stress["books"]] == ORDER[:4]

    put(client, world, "TWO")
    row = home_row(client, stress="true")
    assert row is not None and row["books_in_consensus"] == 2
    stress = row["stress"]
    assert stress["thin_coverage"] is True and stress["one_book_erases"] is True
    assert stress["fragile"] is True
    for book in stress["books"]:
        assert book["erases"] is True
        assert book["best_book_without_key"] is None
        assert book["consensus_without"] is None and book["edge_without"] is None
    assert [b["role"] for b in stress["books"]] == ["best", "consensus", "consensus"]


def _key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (row["event"]["id"], row["market"], row["line"], row["outcome_key"])


def _check_leave_one_out(
    client: TestClient, world: ControlledProvider, event_id: str | None = None
) -> int:
    """For every book of every row (of ``event_id`` only, when given), the screen rebuilt
    without that book's quote. Each rebuilt screen is asked for the row's own league and
    market, which holds the same rows for them as the whole screen."""
    rows = [
        row
        for row in screen(client, stress="true")["rows"]
        if event_id is None or row["event"]["id"] == event_id
    ]
    assert rows
    checked = 0
    for row in rows:
        event_id, market = row["event"]["id"], row["market"]
        narrow = {"league": row["event"]["league"], "market": market}
        for book in row["stress"]["books"]:
            world.drop(event_id, market, book["sportsbook"]["key"])
            client.app.state.cache.clear()  # type: ignore[attr-defined]
            found = [r for r in screen(client, **narrow)["rows"] if _key(r) == _key(row)]
            world.undrop()
            where = (_key(row), book["sportsbook"]["key"])
            if book["erases"]:
                assert found == [], where
            else:
                assert len(found) == 1, where
                assert found[0]["edge"] == book["edge_without"], where
                assert found[0]["consensus_probability"] == book["consensus_without"], where
                assert found[0]["sportsbook"]["key"] == book["best_book_without_key"], where
            checked += 1
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    return checked


def test_leave_one_out_equals_the_screen_without_that_book(
    client: TestClient, world: ControlledProvider, app: FastAPI
) -> None:
    """The oracle: every removal, the best book's included, is the value screen's own
    answer without that one quote (the five fixtures, and the seeded synthetic data at both
    clocks)."""
    set_flag(app, FLAG, True)
    checked = 0
    erased_roles: set[str] = set()
    for name in FIXTURES:
        put(client, world, name)
        stress = stress_of(client)
        erased_roles |= {b["role"] for b in stress["books"] if b["erases"]}
        checked += _check_leave_one_out(client, world, EVENT_UPCOMING)
    world.set_odds(EVENT_UPCOMING, "moneyline", [])
    world._quotes.clear()  # back to the seeded quotes
    for now in (world.current, LATER_NOW):
        world.current = now
        client.app.state.cache.clear()  # type: ignore[attr-defined]
        checked += _check_leave_one_out(client, world)
    assert erased_roles == {"best", "consensus"}
    assert checked > 40


class _Drifting(ControlledProvider):
    """northline's home moneyline price on ``EVENT_UPCOMING`` moves by one American point on
    every read (+150 and up, so always a valid price)."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        self.reads += 1
        found = super().get_odds(event_id, market)
        if (event_id, market) != (EVENT_UPCOMING, "moneyline"):
            return found
        out = []
        for snap in found:
            if snap.sportsbook_id == "northline":
                outcomes = [
                    o.model_copy(update={"price_american": o.price_american + self.reads})
                    if o.key == "home"
                    else o
                    for o in snap.outcomes
                ]
                snap = snap.model_copy(update={"outcomes": outcomes})
            out.append(snap)
        return out


def test_stress_and_row_come_from_one_read(make_app: AppFactory) -> None:
    drifting = _Drifting()
    drifting.set_odds(EVENT_UPCOMING, "moneyline", FIXTURES["OUTLIER"])
    app = make_app(provider=drifting)
    with TestClient(app) as client:
        set_flag(app, FLAG, True)
        set_flag(app, "calculation_provenance", True)
        body = screen(client, stress="true", provenance="true")
    assert body["rows"]
    for row in body["rows"]:
        stress = row["stress"]
        inputs = stress["provenance"]["inputs"]
        assert inputs["quotes"] == row["provenance"]["inputs"]["quotes"]
        assert inputs["clock"] == row["provenance"]["inputs"]["clock"]
        assert len(stress["books"]) == row["books_in_consensus"] + 1
        bests = [b for b in stress["books"] if b["role"] == "best"]
        assert len(bests) == 1 and bests[0]["sportsbook"] == row["sportsbook"]
        assert stress["as_of"] == inputs["clock"]["now"]
        (call,) = stress["provenance"]["calls"]
        assert call["method"] == "value.consensus_stress" and call["version"] == 1
        assert set(call["args"]) == {"market", "line", "keys", "outcome"}
        assert len(stress["provenance"]["fields"]) == 14


#: Where a value row and its stress test may be built: Board._value_row, and the helper
#: only it calls.
_BUILD_PLACES = {"_value_row", "_value_stress"}
_MODELS = {"ConsensusStressOut", "ValueRowOut", "StressBookOut"}
_ALTERNATE = {"model_validate", "model_validate_json", "model_construct", "model_copy"}


def _name_of(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def test_built_in_one_place() -> None:
    """A walk of every module of the application: a call that builds a value row or a
    stress member (by name, or through ``model_validate``, ``model_validate_json``,
    ``model_construct`` or ``model_copy`` on one of those names), or runs
    ``value.consensus_stress`` through ``.calc(`` or ``.run(``, happens only in
    ``Board._value_row`` and ``Board._value_stress``, which only ``_value_row`` calls."""
    problems: list[str] = []
    builds = 0
    stress_callers: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        owner: dict[ast.AST, str] = {}
        for function in ast.walk(tree):
            if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                for inner in ast.walk(function):
                    owner[inner] = function.name  # the innermost function wins (walked later)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            callee = _name_of(node.func)
            built = callee in _MODELS
            if callee in _ALTERNATE and isinstance(node.func, ast.Attribute):
                built = built or _name_of(node.func.value) in _MODELS
            if callee in ("calc", "run") and any(
                isinstance(arg, ast.Constant) and arg.value == "value.consensus_stress"
                for arg in node.args
            ):
                built = True
            where = owner.get(node)
            if callee == "_value_stress":
                stress_callers.append(f"{path.name}:{where}")
            if built:
                builds += 1
                if path.name != "board.py" or where not in _BUILD_PLACES:
                    problems.append(f"{path.relative_to(SRC)}:{node.lineno} in {where}")
    assert problems == []
    assert builds >= 4
    assert stress_callers == ["board.py:_value_row"]


def _patch_method(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], None]
) -> None:
    from oddvex_api.provenance import registry

    method = registry.REGISTRY[("value.consensus_stress", 1)]

    def changed(**kwargs: Any) -> dict[str, Any]:
        out = dict(method.fn(**kwargs))
        change(out)
        return out

    monkeypatch.setitem(
        registry.REGISTRY, ("value.consensus_stress", 1), dataclasses.replace(method, fn=changed)
    )


def test_consistency_check_refuses(
    client: TestClient, world: ControlledProvider, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(app, FLAG, True)
    put(client, world, "DRIVER")

    def other_best(out: dict[str, Any]) -> None:
        out["best_book_key"] = "cardinal"
        out["roles"] = ["consensus", "best", *out["roles"][2:]]

    def one_fewer(out: dict[str, Any]) -> None:
        for name, value in out.items():
            if isinstance(value, list):
                out[name] = value[:-1]

    def two_bests(out: dict[str, Any]) -> None:
        out["roles"] = ["best"] * len(out["roles"])

    for change in (other_best, one_fewer, two_bests):
        with monkeypatch.context() as patch:
            _patch_method(patch, change)
            client.app.state.cache.clear()  # type: ignore[attr-defined]
            response = client.get("/v1/value", params={"stress": "true"})
            assert response.status_code == 500, change.__name__
            assert response.json()["error"]["code"] == "consensus_stress_incomplete"
            assert client.get("/v1/value").status_code == 200


# ------------------------------------------------------- flag off: today's answer
_VALUE_CASES = [case for case in BASELINE_CASES if case.operation == "list_value"]


def _statements(client: TestClient, path: str, params: dict[str, Any]) -> tuple[bytes, list[str]]:
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(" ".join(statement.split()))

    engine = client.app.state.engine  # type: ignore[attr-defined]
    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(path, params=params)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    return response.content, seen


def test_flag_off_is_todays_behaviour(make_app: AppFactory) -> None:
    """Flag off: with or without ``stress=true`` the body is P0.2's baseline byte for byte;
    without the parameter the SQL is the baseline's, with it that plus one ``feature_flags``
    read. Flag on, without the parameter: the baseline bytes and SQL. A value that is not a
    boolean is a 422 whatever the flag says (a listed difference)."""
    recorded = json.loads(STATEMENTS_PATH.read_text())
    with case_clients(make_app) as clients:
        sqlite = clients("frozen").app.state.engine.dialect.name == "sqlite"  # type: ignore[attr-defined]
        for flag_on in (False, True):
            if flag_on:
                set_flag(clients("frozen").app, FLAG, True)  # type: ignore[arg-type]
            for case in _VALUE_CASES:
                client = clients(case.clock)
                client.app.state.cache.clear()  # type: ignore[attr-defined]
                baseline = baseline_path(case).read_bytes()
                plain, statements = _statements(client, case.path, dict(case.params))
                assert plain == baseline, (case.name, flag_on)
                if sqlite:
                    assert statements == recorded[case.name], case.name
                assert len(statements) == 1
                if not flag_on:
                    client.app.state.cache.clear()  # type: ignore[attr-defined]
                    asked, with_param = _statements(
                        client, case.path, {**case.params, "stress": "true"}
                    )
                    assert asked == baseline, case.name
                    assert with_param[: len(statements)] == statements
                    (extra,) = with_param[len(statements) :]
                    assert extra.lower().startswith("select") and "feature_flags" in extra
                response = client.get(case.path, params={"stress": "maybe"})
                assert response.status_code == 422, (case.name, flag_on)


def test_cache_keeps_stress_apart(
    client: TestClient, world: ControlledProvider, app: FastAPI
) -> None:
    set_flag(app, FLAG, True)
    put(client, world, "DRIVER")
    first = home_row(client, stress="true")
    second = home_row(client)
    assert first is not None and "stress" in first
    assert second is not None and "stress" not in second
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    first = home_row(client)
    second = home_row(client, stress="true")
    assert first is not None and "stress" not in first
    assert second is not None and "stress" in second


# ------------------------------------------------------------- the entitlement
def _paid_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    from oddvex_api.entitlements import catalog

    monkeypatch.setitem(
        catalog.CATALOG,
        FLAG,
        catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
    )


def _premium(client: TestClient, admin: dict[str, str], email: str) -> tuple[str, dict[str, str]]:
    headers = auth_headers(client, email)
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    response = client.put(
        f"/v1/admin/users/{user_id}/plan", json={"plan": "premium"}, headers=admin
    )
    assert response.status_code == 200, response.text
    return user_id, headers


def _has_stress(client: TestClient, headers: dict[str, str] | None = None) -> bool:
    response = client.get(
        "/v1/value", params={"stress": "true", "limit": 200}, headers=headers or {}
    )
    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert rows
    present = {"stress" in row for row in rows}
    assert len(present) == 1
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    return present.pop()


def test_entitlement_decides(
    client: TestClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    from oddvex_api.auth.security import create_access_token
    from oddvex_api.db import User

    set_flag(app, FLAG, True)
    set_flag(app, "premium_gating", True)
    admin = admin_headers(client)
    free = auth_headers(client, "free@example.test")
    assert _has_stress(client) and _has_stress(client, free)

    _paid_catalog(monkeypatch)
    assert not _has_stress(client)
    assert not _has_stress(client, free)
    _, premium = _premium(client, admin, "premium@example.test")
    assert _has_stress(client, premium)

    settings = app.state.settings
    expired_id, _ = _premium(client, admin, "expired@example.test")
    token, _ = create_access_token(
        expired_id,
        "user",
        settings.jwt_secret,
        60,
        now=app.state.provider.now() - timedelta(days=400),
    )
    assert not _has_stress(client, {"Authorization": f"Bearer {token}"})

    _, logged_out = _premium(client, admin, "logout@example.test")
    assert client.post("/v1/auth/logout", headers=logged_out).status_code in (200, 204)
    assert not _has_stress(client, logged_out)

    _, changed = _premium(client, admin, "changed@example.test")
    response = client.post(
        "/v1/me/password",
        json={"current_password": PASSWORD, "new_password": PASSWORD[::-1]},
        headers=changed,
    )
    assert response.status_code in (200, 204), response.text
    assert not _has_stress(client, changed)

    suspended_id, suspended = _premium(client, admin, "suspended@example.test")
    response = client.post(
        f"/v1/admin/users/{suspended_id}/suspend", json={"reason": "test"}, headers=admin
    )
    assert response.status_code == 200, response.text
    assert not _has_stress(client, suspended)

    inactive_id, inactive = _premium(client, admin, "inactive@example.test")
    deleted_id, deleted = _premium(client, admin, "deleted@example.test")
    with app.state.session_factory() as db:
        user = db.get(User, inactive_id)
        assert user is not None
        user.is_active = False
        gone = db.get(User, deleted_id)
        db.delete(gone)
        db.commit()
    assert not _has_stress(client, inactive)
    assert not _has_stress(client, deleted)

    for bad in ("not-a-token", token[:-4] + "abcd"):
        assert not _has_stress(client, {"Authorization": f"Bearer {bad}"})
    assert _has_stress(client, premium)


def test_optional_account_matches_authenticate(client: TestClient, app: FastAPI) -> None:
    """Every token case through the strict non-raising reader and through
    ``get_optional_user``: the reader returns the user exactly when the other returns it
    without raising."""
    from fastapi.security import HTTPAuthorizationCredentials

    from oddvex_api.auth.security import create_access_token
    from oddvex_api.db import User
    from oddvex_api.deps import get_optional_user, optional_account
    from oddvex_api.errors import ApiError

    settings = app.state.settings
    ids: dict[str, str] = {}
    tokens: dict[str, str | None] = {"none": None, "malformed": "not-a-token"}
    for name in ("valid", "inactive", "bumped", "suspended", "deleted", "expired"):
        headers = auth_headers(client, f"{name}@example.test")
        ids[name] = client.get("/v1/me", headers=headers).json()["id"]
        tokens[name] = headers["Authorization"].split(" ", 1)[1]
    valid = tokens["valid"]
    assert valid is not None
    tokens["wrong_signature"] = valid[:-4] + ("abcd" if not valid.endswith("abcd") else "efgh")
    tokens["expired"], _ = create_access_token(
        ids["expired"],
        "user",
        settings.jwt_secret,
        60,
        now=app.state.provider.now() - timedelta(days=400),
    )
    with app.state.session_factory() as db:
        for name, change in (
            ("inactive", {"is_active": False}),
            ("bumped", {"token_version": 7}),
            ("suspended", {"status": "suspended"}),
        ):
            user = db.get(User, ids[name])
            for attribute, value in change.items():
                setattr(user, attribute, value)
        db.delete(db.get(User, ids["deleted"]))
        db.commit()
    outcomes: dict[str, bool] = {}
    with app.state.session_factory() as db:
        for name, token in tokens.items():
            credentials = (
                None
                if token is None
                else HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
            )
            strict = optional_account(db, settings, credentials)
            try:
                reference = get_optional_user(None, db, settings, credentials)  # type: ignore[arg-type]
            except ApiError:
                reference = None
            assert (strict is None) == (reference is None), name
            if strict is not None:
                assert reference is not None and strict.id == reference.id, name
            outcomes[name] = strict is not None
    assert outcomes == {
        "none": False,
        "malformed": False,
        "valid": True,
        "inactive": False,
        "bumped": False,
        "suspended": False,
        "deleted": False,
        "expired": False,
        "wrong_signature": False,
    }


def test_suppressed_viewer_gets_no_stress(client: TestClient, app: FastAPI) -> None:
    """A viewer in Quiet Mode gets P0.6's answer for a market-free provider: no rows, so no
    stress members, and the header."""
    set_flag(app, FLAG, True)
    enable_hook(app)
    headers = auth_headers(client, "quiet@example.test")
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    make_quiet(app, user_id, "quiet_user", app.state.provider.now())
    response = client.get("/v1/value", params={"stress": "true"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["rows"] == []
    assert response.headers["X-OddVex-Suppressed"] == "user"
    assert screen(client, stress="true")["rows"]
