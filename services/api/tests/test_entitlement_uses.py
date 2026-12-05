"""F01: counting uses of a capped allowance (``entitlements/uses.py``).

The last use is taken once even when two sessions ask for it together: on PostgreSQL
(when the external database is configured) with two real sessions, the second blocked on
the first's uncommitted write; on SQLite in turn, its one writer."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from oddvex_api.db import EntitlementUse
from oddvex_api.entitlements import uses

from .conftest import EXTERNAL_DATABASE_URL, AppFactory, auth_headers

FEATURE = "check_my_bet.checks_per_day"
DAY = datetime(2026, 3, 14, tzinfo=UTC)


@pytest.fixture
def world(make_app: AppFactory) -> Iterator[tuple[FastAPI, str]]:
    app = make_app()
    with TestClient(app) as client:
        headers = auth_headers(client)
        user_id = str(client.get("/v1/me", headers=headers).json()["id"])
        yield app, user_id


def _row(app: FastAPI, user_id: str) -> tuple[datetime, int] | None:
    with app.state.session_factory() as db:
        row = db.get(EntitlementUse, (user_id, FEATURE))
        return None if row is None else (row.window_start, row.used)


def test_the_window_is_the_utc_day() -> None:
    late = datetime(2026, 3, 14, 23, 59, tzinfo=UTC)
    assert uses.day_window(late) == DAY
    assert uses.day_window(late + timedelta(minutes=1)) == DAY + timedelta(days=1)
    assert uses.resets_at(DAY) == DAY + timedelta(days=1)


def test_take_counts_to_the_limit_and_restarts_in_a_new_window(
    world: tuple[FastAPI, str],
) -> None:
    app, user_id = world
    with app.state.session_factory() as db:
        assert uses.take(db, user_id, FEATURE, 0, DAY) is False
        db.commit()
    assert _row(app, user_id) is None  # a limit below 1 writes nothing
    for expected in (1, 2, 3):
        with app.state.session_factory() as db:
            assert not uses.exhausted(db, user_id, FEATURE, 3, DAY)
            assert uses.take(db, user_id, FEATURE, 3, DAY) is True
            db.commit()
        assert _row(app, user_id) == (DAY, expected)
    with app.state.session_factory() as db:
        assert uses.exhausted(db, user_id, FEATURE, 3, DAY)
        assert uses.take(db, user_id, FEATURE, 3, DAY) is False
        db.commit()
    assert _row(app, user_id) == (DAY, 3)
    tomorrow = DAY + timedelta(days=1)
    with app.state.session_factory() as db:
        assert uses.used_in(db, user_id, FEATURE, tomorrow) == 0
        assert uses.take(db, user_id, FEATURE, 3, tomorrow) is True
        db.commit()
    assert _row(app, user_id) == (tomorrow, 1)
    with app.state.session_factory() as db:
        assert len(db.scalars(select(EntitlementUse)).all()) == 1


def test_two_sessions_in_turn_take_the_last_use_once(world: tuple[FastAPI, str]) -> None:
    app, user_id = world
    factory = app.state.session_factory
    with factory() as db:
        assert uses.take(db, user_id, FEATURE, 2, DAY)
        db.commit()
    first: Session = factory()
    second: Session = factory()
    try:
        assert uses.take(first, user_id, FEATURE, 2, DAY) is True
        first.commit()
        assert uses.take(second, user_id, FEATURE, 2, DAY) is False
        second.commit()
    finally:
        first.close()
        second.close()
    assert _row(app, user_id) == (DAY, 2)


postgres_only = pytest.mark.skipif(
    not (EXTERNAL_DATABASE_URL or "").startswith("postgresql"),
    reason="needs the external PostgreSQL database (ODDVEX_TEST_DATABASE_URL)",
)


def _race(app: FastAPI, user_id: str, limit: int) -> tuple[bool, bool]:
    """Session A takes a use and holds its transaction open; session B, in a thread,
    asks for one too and must wait for A's uncommitted write. Then A commits and B finishes."""
    factory = app.state.session_factory
    first: Session = factory()
    results: dict[str, bool] = {}
    started = threading.Event()

    pids: dict[str, int] = {}

    def second_session() -> None:
        with factory() as second:
            pids["second"] = int(second.scalar(text("select pg_backend_pid()")))
            started.set()
            results["second"] = uses.take(second, user_id, FEATURE, limit, DAY)
            second.commit()

    try:
        results["first"] = uses.take(first, user_id, FEATURE, limit, DAY)
        first_pid = int(first.scalar(text("select pg_backend_pid()")))
        thread = threading.Thread(target=second_session)
        thread.start()
        assert started.wait(10)
        # B is blocked behind A's uncommitted write: the server says A's backend blocks B's
        # (polled, so a slow machine only waits longer; it never passes early).
        blocked = False
        deadline = time.monotonic() + 30
        with factory() as watcher:
            while not blocked and time.monotonic() < deadline:
                blockers = watcher.scalar(
                    text("select pg_blocking_pids(:pid)"), {"pid": pids["second"]}
                )
                watcher.rollback()
                blocked = first_pid in (blockers or [])
                if not blocked:
                    time.sleep(0.02)
        assert blocked, "session B never waited on session A"
        assert thread.is_alive()
        first.commit()
        thread.join(30)
        assert not thread.is_alive()
    finally:
        first.close()
    return results["first"], results["second"]


@postgres_only
def test_on_postgres_two_sessions_racing_for_the_last_use_take_it_once(
    world: tuple[FastAPI, str],
) -> None:
    app, user_id = world
    factory = app.state.session_factory
    with factory() as db:
        assert uses.take(db, user_id, FEATURE, 3, DAY) and uses.take(db, user_id, FEATURE, 3, DAY)
        db.commit()
    # The conditional update: one use left, two takers.
    assert _race(app, user_id, 3) == (True, False)
    assert _row(app, user_id) == (DAY, 3)


@postgres_only
def test_on_postgres_two_first_uses_racing_insert_once(world: tuple[FastAPI, str]) -> None:
    """No row yet: A inserts, B's insert waits on the key, does nothing, and B's update
    then sees A's row (limit 1: nothing left)."""
    app, user_id = world
    assert _race(app, user_id, 1) == (True, False)
    assert _row(app, user_id) == (DAY, 1)
