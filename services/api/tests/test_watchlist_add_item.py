"""The watchlist add logic moved into ``watchlist.service.add_item`` (F14).

``POST /v1/watchlist`` keeps its answers and audit rows: 201 and one ``watchlist.add`` row
for a new item, 200 and no row for an item already watched, and 200 with the other
request's row (no audit row) when a concurrent request inserted the same item between the
existence check and the insert. Before F14 that last case was a flush, an
``IntegrityError`` and a rollback of the whole session; now the insert is
``ON CONFLICT DO NOTHING``, so an earlier write in the same transaction survives. Run on
SQLite and, with ``ODDVEX_TEST_DATABASE_URL``, on PostgreSQL.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import AuditLog, WatchlistItem, new_id, utcnow
from oddvex_api.watchlist import service

TEAM = "team_nba_hct"
LABEL = "Harbor City Tides"


def _user_id(client: TestClient, headers: dict[str, str]) -> str:
    return client.get("/v1/me", headers=headers).json()["id"]  # type: ignore[no-any-return]


def _audit(app: FastAPI, user_id: str) -> list[tuple[str, Any]]:
    with app.state.session_factory() as db:
        rows = db.scalars(
            select(AuditLog).where(AuditLog.user_id == user_id).order_by(AuditLog.id)
        ).all()
        return [(row.action, row.details) for row in rows if row.action.startswith("watchlist")]


def _insert_elsewhere(app: FastAPI, user_id: str) -> str:
    """Another session adds the same item and commits: the concurrent request."""
    other = new_id()
    with app.state.session_factory() as db:
        db.add(
            WatchlistItem(
                id=other,
                user_id=user_id,
                kind="team",
                ref_id=TEAM,
                label=LABEL,
                league="nba",
                created_at=utcnow(),
            )
        )
        db.commit()
    return other


def _miss_once(monkeypatch: pytest.MonkeyPatch, app: FastAPI, user_id: str) -> dict[str, str]:
    """Another session has inserted and committed the same item, and the first existence
    check misses it: what a concurrent request looks like between the check and the
    insert. (The row is written first so that SQLite, which has one writer at a time, can
    run the case too.)"""
    real = service.existing_item
    state = {"other": _insert_elsewhere(app, user_id)}
    missed: list[bool] = []

    def check(db: Any, *args: Any) -> Any:
        if not missed:
            missed.append(True)
            return None
        return real(db, *args)

    monkeypatch.setattr(service, "existing_item", check)
    return state


def test_the_route_answers_as_before(
    app: FastAPI, client: TestClient, headers: dict[str, str]
) -> None:
    user_id = _user_id(client, headers)
    created = client.post("/v1/watchlist", json={"kind": "team", "ref_id": TEAM}, headers=headers)
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["kind"], body["ref_id"], body["label"], body["league"]) == (
        "team",
        TEAM,
        LABEL,
        "nba",
    )
    assert body["available"] is True and body["team"]["id"] == TEAM
    assert _audit(app, user_id) == [("watchlist.add", {"kind": "team", "ref_id": TEAM})]

    again = client.post("/v1/watchlist", json={"kind": "team", "ref_id": TEAM}, headers=headers)
    assert again.status_code == 200
    assert again.json() == body
    assert len(_audit(app, user_id)) == 1

    missing = client.post(
        "/v1/watchlist", json={"kind": "team", "ref_id": "team_nope"}, headers=headers
    )
    assert missing.status_code == 404
    assert missing.json()["error"] == {
        "code": "not_found",
        "message": "Team 'team_nope' was not found",
    }


def test_the_route_returns_the_concurrent_row(
    app: FastAPI, client: TestClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = _user_id(client, headers)
    state = _miss_once(monkeypatch, app, user_id)
    answer = client.post("/v1/watchlist", json={"kind": "team", "ref_id": TEAM}, headers=headers)
    assert answer.status_code == 200, answer.text
    assert answer.json()["id"] == state["other"]
    assert _audit(app, user_id) == []
    with app.state.session_factory() as db:
        rows = db.scalars(select(WatchlistItem).where(WatchlistItem.user_id == user_id)).all()
    assert [row.id for row in rows] == [state["other"]]


def test_add_item_keeps_an_earlier_write_of_the_transaction(
    app: FastAPI, client: TestClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = _user_id(client, headers)
    state = _miss_once(monkeypatch, app, user_id)
    board: Any = SimpleNamespace(provider=app.state.provider)
    with app.state.session_factory() as db:
        db.add(AuditLog(action="fixture.earlier", user_id=user_id, details={"n": 1}))
        db.flush()
        item, inserted = service.add_item(db, board, user_id, "team", TEAM)
        assert (item.id, inserted) == (state["other"], False)
        db.commit()
    with app.state.session_factory() as db:
        kept = db.scalars(select(AuditLog.action).where(AuditLog.user_id == user_id)).all()
    assert "fixture.earlier" in kept


def test_add_item_never_commits(app: FastAPI, client: TestClient, headers: dict[str, str]) -> None:
    user_id = _user_id(client, headers)
    board: Any = SimpleNamespace(provider=app.state.provider)
    with app.state.session_factory() as db:
        item, inserted = service.add_item(db, board, user_id, "team", TEAM)
        assert inserted and item.label == LABEL
        again, inserted_again = service.add_item(db, board, user_id, "team", TEAM)
        assert (again.id, inserted_again) == (item.id, False)
        db.rollback()
    with app.state.session_factory() as db:
        assert db.scalars(select(WatchlistItem).where(WatchlistItem.user_id == user_id)).all() == []
