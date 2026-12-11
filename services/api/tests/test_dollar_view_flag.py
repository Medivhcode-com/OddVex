"""F06: the ``dollar_view`` flag and entitlement, and that off is exactly before F06.

Synthetic provider at the frozen clocks, accounts ``@example.test``; nothing reads the wall
clock or waits.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Feature
from oddvex_api.flags.service import set_flag

from .conftest import FROZEN_NOW, register
from .provenance_support import (
    BASELINE_CASES,
    DOLLAR_CASES,
    DOLLARS,
    EVENT_UPCOMING,
    baseline_path,
    build_tracker_accounts,
    canonical,
    case_clients,
    run_case,
)
from .suppression_support import enable_hook, make_quiet

Clients = Callable[[str], TestClient]
ODDS = f"/v1/events/{EVENT_UPCOMING}/odds"


@pytest.fixture
def clients(make_app: Callable[..., Any]) -> Iterator[Clients]:
    with case_clients(make_app) as factory:
        yield factory


def _flag(client: TestClient, key: str, enabled: bool) -> None:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        set_flag(db, key, enabled)
        db.commit()


class _Selects:
    def __init__(self, client: TestClient) -> None:
        self.flag_reads = 0
        self.statements: list[str] = []
        self.engine = client.app.state.engine  # type: ignore[attr-defined]

    def __call__(self, conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        text = " ".join(statement.split()).lower()
        self.statements.append(text)
        if text.startswith("select") and "feature_flags" in text:
            self.flag_reads += 1

    def __enter__(self) -> _Selects:
        event.listen(self.engine, "before_cursor_execute", self)
        return self

    def __exit__(self, *exc: object) -> None:
        event.remove(self.engine, "before_cursor_execute", self)


def _has_dollars(content: bytes) -> bool:
    return b"dollars" in content


# ------------------------------------------------------------- flag off
def test_flag_off_a_dollar_request_is_the_request_without_it_plus_one_flag_read(
    clients: Clients,
) -> None:
    """Every Dollar View case with the flag off: the same status and body as the request
    without the parameter, and exactly one more SELECT, of ``feature_flags``. The
    tracker writes made with the parameter are the baseline bodies of the code before."""
    accounts = build_tracker_accounts(clients("frozen"), DOLLARS)
    compared = 0
    for case in DOLLAR_CASES:
        client = clients(case.clock)
        if case.captured is not None:
            status, content = run_case(case, client, accounts)
            assert status in (200, 201), case.name
            assert canonical(case, content) == baseline_path(case).read_bytes(), case.name
            continue
        with _Selects(client) as without:
            plain = run_case(case, client, accounts)
        with _Selects(client) as asked:
            dollars = run_case(case, client, accounts, DOLLARS)
        assert dollars == plain, case.name
        assert asked.flag_reads == without.flag_reads + 1, case.name
        assert len(asked.statements) == len(without.statements) + 1, case.name
        compared += 1
    assert compared > 40


def test_values_that_are_not_true_are_ignored_and_read_nothing(clients: Clients) -> None:
    client = clients("frozen")
    _flag(client, "dollar_view", True)
    with _Selects(client) as without:
        plain = client.get(ODDS)
    for value in ("false", "0", "no", "maybe", "", "TRUE!"):
        with _Selects(client) as asked:
            answer = client.get(ODDS, params={"dollar_view": value})
        assert (answer.status_code, answer.content) == (200, plain.content), value
        assert asked.statements == without.statements, value
    assert _has_dollars(client.get(ODDS, params={"dollar_view": "TRUE"}).content)


# -------------------------------------------------------------- flag on
def test_flag_on_without_the_parameter_every_default_body_and_read_is_unchanged(
    clients: Clients,
) -> None:
    accounts = build_tracker_accounts(clients("frozen"))
    for clock in ("frozen", "later"):
        _flag(clients(clock), "dollar_view", True)
    different = []
    for case in BASELINE_CASES:
        client = clients(case.clock)
        if case.captured is not None:
            continue
        _flag(client, "dollar_view", False)
        with _Selects(client) as off:
            status_off, before = run_case(case, client, accounts)
        _flag(client, "dollar_view", True)
        with _Selects(client) as on:
            status_on, after = run_case(case, client, accounts)
        if (status_on, after) != (status_off, before) or on.statements != off.statements:
            different.append(case.name)
        if canonical(case, after) != baseline_path(case).read_bytes():
            different.append(case.name)
    assert different == []


# --------------------------------------------------------- the entitlement
def test_free_for_a_free_account_a_premium_account_and_a_visitor_with_gating_on(
    client: TestClient,
) -> None:
    _flag(client, "dollar_view", True)
    _flag(client, "premium_gating", True)
    free = register(client, "free@example.test")
    premium = register(client, "premium@example.test")
    from oddvex_api.db import User

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, premium["user"]["id"])
        assert user is not None
        user.plan = "premium"
        db.commit()
    for headers in (
        {},
        {"Authorization": f"Bearer {free['access_token']}"},
        {"Authorization": f"Bearer {premium['access_token']}"},
    ):
        answer = client.get(ODDS, params=DOLLARS, headers=headers)
        assert answer.status_code == 200 and _has_dollars(answer.content), headers
    document = client.get(
        "/v1/me/entitlements", headers={"Authorization": f"Bearer {free['access_token']}"}
    ).json()
    assert json.dumps(document).count("dollar_view") >= 1


def test_a_no_from_the_entitlement_gives_the_answer_without_dollars(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _flag(client, "dollar_view", True)
    _flag(client, "premium_gating", True)
    monkeypatch.setitem(
        catalog.CATALOG,
        "dollar_view",
        Feature(free=NOT_INCLUDED, premium=NOT_INCLUDED, pro=NOT_INCLUDED),
    )
    plain = client.get(ODDS)
    answer = client.get(ODDS, params=DOLLARS)
    assert (answer.status_code, answer.content) == (200, plain.content)


def test_a_bad_token_counts_as_a_visitor_and_never_fails_a_public_screen(
    client: TestClient,
) -> None:
    _flag(client, "dollar_view", True)
    account = register(client, "old@example.test")
    settings = client.app.state.settings  # type: ignore[attr-defined]
    expired = jwt.encode(
        {
            "sub": account["user"]["id"],
            "iat": int((FROZEN_NOW - timedelta(days=2)).timestamp()),
            "exp": int((FROZEN_NOW - timedelta(days=1)).timestamp()),
            "iss": "oddvex-api",
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    for token in ("not-a-token", expired):
        answer = client.get(ODDS, params=DOLLARS, headers={"Authorization": f"Bearer {token}"})
        assert answer.status_code == 200 and _has_dollars(answer.content)
        # The same token on a route that needs an account is still refused.
        bets = client.get("/v1/bets", params=DOLLARS, headers={"Authorization": f"Bearer {token}"})
        assert bets.status_code == 401


def test_queries_of_a_dollar_request(client: TestClient) -> None:
    """A dollar request reads the flag; with it on, the entitlement adds two flag reads
    for a visitor, and an account adds its user row (grants only while entitlement keys
    are on). Measured here, and the figures stated in docs/features/f06.md."""
    _flag(client, "dollar_view", True)
    account = register(client, "count@example.test")
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    with _Selects(client) as plain:
        client.get(ODDS)
    with _Selects(client) as visitor:
        client.get(ODDS, params=DOLLARS)
    assert visitor.flag_reads - plain.flag_reads == 3
    assert len(visitor.statements) - len(plain.statements) == 3
    with _Selects(client) as signed_plain:
        client.get(ODDS, headers=headers)
    with _Selects(client) as signed:
        client.get(ODDS, params=DOLLARS, headers=headers)
    assert len(signed.statements) - len(signed_plain.statements) == 4


# ------------------------------------------------------------ suppression
def test_a_suppressed_viewer_gets_no_prices_and_so_no_dollars(client: TestClient) -> None:
    _flag(client, "dollar_view", True)
    _flag(client, "profile_settings", True)
    enable_hook(client.app)  # type: ignore[arg-type]
    account = register(client, "quiet@example.test")
    make_quiet(client.app, account["user"]["id"], "quiet_user", FROZEN_NOW)  # type: ignore[arg-type]
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    for path in (ODDS, "/v1/events", "/v1/props", "/v1/value"):
        answer = client.get(path, params=DOLLARS, headers=headers)
        assert answer.status_code == 200, path
        assert answer.headers.get("X-OddVex-Suppressed") == "user", path
        assert b'"american"' not in answer.content and not _has_dollars(answer.content), path


# ------------------------------------------------------------ connections
class _Connections:
    """The most pooled connections the application held at once during the block."""

    def __init__(self, client: TestClient) -> None:
        self.engine = client.app.state.engine  # type: ignore[attr-defined]
        self.held = 0
        self.peak = 0

    def _checkout(self, *args: Any) -> None:
        self.held += 1
        self.peak = max(self.peak, self.held)

    def _checkin(self, *args: Any) -> None:
        self.held -= 1

    def __enter__(self) -> _Connections:
        event.listen(self.engine, "checkout", self._checkout)
        event.listen(self.engine, "checkin", self._checkin)
        return self

    def __exit__(self, *exc: object) -> None:
        event.remove(self.engine, "checkout", self._checkout)
        event.remove(self.engine, "checkin", self._checkin)


def test_a_dollar_request_holds_one_pooled_connection(client: TestClient) -> None:
    """Review round 1: the flag and entitlement were read on a second session while the
    request's own session (``CurrentUserDep``) held a connection, so a burst of dollar
    requests could take the pool's connections two at a time and wait on each other until
    the pool timed out. They are read on the request's session now."""
    _flag(client, "dollar_view", True)
    _flag(client, "profile_settings", True)
    account = register(client, "pool@example.test")
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    calls: list[tuple[str, Callable[[], Any]]] = [
        ("list_bets", lambda: client.get("/v1/bets", params=DOLLARS, headers=headers)),
        (
            "update_profile",
            lambda: client.patch("/v1/me/profile", json={"dollar_view": True}, headers=headers),
        ),
        ("event_odds", lambda: client.get(ODDS, params=DOLLARS, headers=headers)),
        ("event_odds_visitor", lambda: client.get(ODDS, params=DOLLARS)),
        (
            "no_vig",
            lambda: client.post("/v1/quant/no-vig", params=DOLLARS, json={"odds": [-110, 120]}),
        ),
    ]
    for name, call in calls:
        with _Connections(client) as connections:
            answer = call()
        assert answer.status_code == 200, (name, answer.status_code, answer.text[:200])
        assert connections.peak == 1, (name, connections.peak)
