"""The suppression hook itself (P0.6): ``suppression.check``.

It answers "suppressed" exactly when the ``suppression_hook`` flag is on and P0.4's
``suppression_state`` says the user is quiet. Every time is passed in; nothing reads a
clock.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from oddvex_api.flags.catalog import KNOWN_FLAGS
from oddvex_api.profile import service as profile
from oddvex_api.suppression import verdict as verdict_module
from oddvex_api.suppression.hook import FLAG, check
from oddvex_api.suppression.verdict import HEADER, NOT_SUPPRESSED, Verdict

from .conftest import ADMIN_EMAIL, FROZEN_NOW, admin_headers, auth_headers, set_flag
from .suppression_support import enable_hook

T = FROZEN_NOW
HOUR = timedelta(hours=1)


@pytest.fixture
def world(make_app: Any) -> Iterator[tuple[FastAPI, Session, str]]:
    app = make_app(admin_emails=ADMIN_EMAIL)
    with TestClient(app) as client:
        user_id = client.get("/v1/me", headers=auth_headers(client)).json()["id"]
        with app.state.session_factory() as db:
            yield app, db, user_id


class _Statements:
    """Collects the SQL statements a block of code runs on one engine."""

    def __init__(self, app: FastAPI) -> None:
        self.engine = app.state.engine
        self.seen: list[str] = []

    def _record(self, *args: Any) -> None:
        self.seen.append(str(args[2]))

    def __enter__(self) -> _Statements:
        event.listen(self.engine, "before_cursor_execute", self._record)
        return self

    def __exit__(self, *exc: object) -> None:
        event.remove(self.engine, "before_cursor_execute", self._record)

    def touching(self, table: str) -> list[str]:
        return [sql for sql in self.seen if table in sql]


def test_the_flag_is_in_the_catalog_and_off_by_default() -> None:
    spec = KNOWN_FLAGS[FLAG]
    assert FLAG == "suppression_hook"
    assert spec.default is False and spec.default_in_production is None
    assert "Quiet Mode" in spec.description


def test_the_verdict_module_imports_nothing_from_the_application() -> None:
    """board.py and the clients' tests import it; it must stay a leaf (no import cycle)."""
    source = verdict_module.__file__
    assert source is not None
    with open(source, encoding="utf-8") as handle:
        text = handle.read()
    assert "from .." not in text and "oddvex_api" not in text.replace('"""', "")
    assert HEADER == "X-OddVex-Suppressed"
    assert Verdict(False, None) == NOT_SUPPRESSED


def test_flag_off_answers_not_suppressed_without_reading_the_profile(
    world: tuple[FastAPI, Session, str],
) -> None:
    app, db, user_id = world
    profile.set_quiet(db, user_id, on=True, source="user", now=T)
    db.commit()
    with _Statements(app) as statements:
        assert check(db, user_id, T) == NOT_SUPPRESSED
    assert statements.touching("feature_flags")
    assert statements.touching("profile_settings") == []


def test_an_anonymous_viewer_is_never_suppressed_and_costs_no_query(
    world: tuple[FastAPI, Session, str],
) -> None:
    app, db, _ = world
    enable_hook(app)
    with _Statements(app) as statements:
        assert check(db, None, T) == NOT_SUPPRESSED
    assert statements.seen == []


@pytest.mark.parametrize(
    ("source", "expected"), [("user", Verdict(True, "user")), ("plan", Verdict(True, "plan"))]
)
def test_a_quiet_user_is_suppressed_with_its_source(
    world: tuple[FastAPI, Session, str], source: str, expected: Verdict
) -> None:
    app, db, user_id = world
    enable_hook(app)
    if source == "plan":
        profile.set_plan_mode(db, user_id, mode="on", now=T)
    profile.set_quiet(db, user_id, on=True, source=source, now=T)  # type: ignore[arg-type]
    db.commit()
    assert check(db, user_id, T) == expected
    assert check(db, user_id, T).suppressed is True


def test_plan_mode_alone_ended_quiets_and_unknown_users_are_not_suppressed(
    world: tuple[FastAPI, Session, str],
) -> None:
    app, db, user_id = world
    enable_hook(app)
    assert check(db, user_id, T) == NOT_SUPPRESSED  # no profile row at all
    profile.set_plan_mode(db, user_id, mode="on", now=T)
    db.commit()
    assert check(db, user_id, T) == NOT_SUPPRESSED  # P0.4: Plan Mode alone never suppresses
    profile.set_quiet(db, user_id, on=True, source="user", now=T, until=T + HOUR)
    db.commit()
    assert check(db, user_id, T + HOUR - timedelta(seconds=1)).suppressed is True
    assert check(db, user_id, T + HOUR) == NOT_SUPPRESSED  # the quiet has ended by itself
    assert check(db, "0" * 32, T) == NOT_SUPPRESSED


def test_now_must_be_timezone_aware_whatever_the_flag(
    world: tuple[FastAPI, Session, str],
) -> None:
    app, db, user_id = world
    for enabled in (False, True):
        enable_hook(app, enabled)
        with pytest.raises(ValueError, match="timezone-aware"):
            check(db, user_id, T.replace(tzinfo=None))
        with pytest.raises(ValueError, match="timezone-aware"):
            check(db, None, T.replace(tzinfo=None))


def test_suppression_is_never_gated_by_a_plan(make_app: Any) -> None:
    """Safety features are always free: with plan gating on, a free user is suppressed."""
    app = make_app(admin_emails=ADMIN_EMAIL)
    with TestClient(app) as client:
        admin = admin_headers(client)
        set_flag(client, admin, "premium_gating", True)
        user_headers = auth_headers(client)
        user_id = client.get("/v1/me", headers=user_headers).json()["id"]
        plan = client.get("/v1/me/entitlements", headers=user_headers)
        assert plan.status_code == 200 and plan.json()["plan"] == "free"
        enable_hook(app)
        with app.state.session_factory() as db:
            profile.set_quiet(db, user_id, on=True, source="user", now=T)
            db.commit()
            assert check(db, user_id, T) == Verdict(True, "user")
