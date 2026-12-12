"""F14 Import-First Setup, the "Done when" line: "a new fixture user reaches a populated
Today screen in one flow and nothing is saved without confirmation".

Synthetic provider at the frozen clock, the mock sync provider's bet history, accounts
registered here. No wall clock, no sleep. F04's followed-games rule shows at most two cards
and counts the rest in ``more.watchlist``, so each test asserts the stored watchlist itself,
not only Today.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from oddvex_api.db import AuditLog, Base, ProfileSettings, User, WatchlistItem
from oddvex_api.errors import ApiError
from oddvex_api.today import copy as today_copy

from .conftest import AppFactory, auth_headers
from .onboarding_support import (
    CONFIRM,
    PROPOSAL,
    SLIP_MATCHED,
    SLIP_PROPOSAL,
    SYNC_PROPOSAL,
    SYNC_TEAMS,
    connect_and_import,
    set_flags,
    statements,
    team,
    watched,
    writes,
)

#: Followed games live or starting within 12 hours of the frozen clock, per proposed team.
MLB_TODAY = "evt_mlb_20260314_3"  # Sunhaven Skylarks, 20:00
NHL_TODAY = "evt_nhl_20260314_3"  # Frostholm Glaciers and Winterbourne Lodestars, 21:00


@pytest.fixture
def flow_app(make_app: AppFactory) -> FastAPI:
    return make_app()


@pytest.fixture
def flow(flow_app: FastAPI) -> Any:
    with TestClient(flow_app) as client:
        set_flags(flow_app)
        yield client


def _today(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.get("/v1/me/today", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _assert_empty_today(client: TestClient, headers: dict[str, str]) -> None:
    today = _today(client, headers)
    assert today["cards"] == []
    assert today["message"] == today_copy.NOTHING_NEEDS_ATTENTION
    assert today["more"]["watchlist"] == 0


def _new_user_after_import(client: TestClient) -> dict[str, str]:
    headers = auth_headers(client, "newcomer@example.test")
    _assert_empty_today(client, headers)
    run = connect_and_import(client, headers)
    assert run["imported_count"] == 10
    # The ten imported bets are settled: Today has nothing yet.
    _assert_empty_today(client, headers)
    return headers


def _profile(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.get("/v1/me/profile", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_new_user_reaches_populated_today_through_sync(flow: TestClient) -> None:
    headers = _new_user_after_import(flow)
    proposal = flow.post(PROPOSAL, json={"source": "bets"}, headers=headers)
    assert proposal.status_code == 200, proposal.text
    assert proposal.json() == SYNC_PROPOSAL

    # The user ticks the state and three of the ten teams; nothing else.
    chosen = ["team_mlb_snh", "team_nhl_frh", "team_soccer_csr"]
    body = {"profile": {"state": "NJ"}, "watchlist": [team(t) for t in chosen]}
    confirmed = flow.post(CONFIRM, json=body, headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert [(i["ref_id"], i["created"]) for i in confirmed.json()["watchlist"]] == [
        (t, True) for t in chosen
    ]
    by_id = {t["team_id"]: t for t in SYNC_TEAMS}
    assert watched(flow, headers) == sorted(
        (t, by_id[t]["name"], by_id[t]["league"]) for t in chosen
    )
    profile = _profile(flow, headers)
    assert profile["state"] == "NJ"
    assert profile["unit_size"] is None
    assert profile["books_held"] == []
    assert profile["version"] == 1
    assert confirmed.json()["profile"] == profile

    today = _today(flow, headers)
    assert [card["id"] for card in today["cards"]] == [
        f"watchlist_game:{MLB_TODAY}",
        f"watchlist_game:{NHL_TODAY}",
    ]
    # Castlereach United has no game in the window; Sunhaven Skylarks' second game
    # (evt_mlb_20260315_0, 02:00) is the third followed game.
    assert today["more"]["watchlist"] == 1
    assert today["needs_attention"] is True


def test_confirm_of_every_proposal_saves_every_proposal(flow: TestClient) -> None:
    headers = _new_user_after_import(flow)
    proposal = flow.post(PROPOSAL, json={"source": "bets"}, headers=headers).json()
    assert proposal == SYNC_PROPOSAL
    body = {
        "profile": {"state": "NJ", "unit_size": proposal["unit_size"]["amount"]},
        "watchlist": [team(t["team_id"]) for t in proposal["teams"]],
    }
    confirmed = flow.post(CONFIRM, json=body, headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert watched(flow, headers) == sorted(
        (t["team_id"], t["name"], t["league"]) for t in SYNC_TEAMS
    )
    profile = _profile(flow, headers)
    assert (profile["state"], profile["unit_size"], profile["books_held"]) == ("NJ", 22.5, [])
    today = _today(flow, headers)
    assert [card["id"] for card in today["cards"]] == [
        f"watchlist_game:{MLB_TODAY}",
        f"watchlist_game:{NHL_TODAY}",
    ]
    # evt_soccer_20260314_3 (Dunhallow Town), evt_mlb_20260315_0 (Sunhaven Skylarks) and
    # evt_nhl_20260315_0 (Stonewick Gantries).
    assert today["more"]["watchlist"] == 3


def test_new_user_reaches_populated_today_through_one_slip(flow: TestClient) -> None:
    headers = auth_headers(flow, "slip-newcomer@example.test")
    _assert_empty_today(flow, headers)
    proposal = flow.post(PROPOSAL, json={"source": "slip", "text": SLIP_MATCHED}, headers=headers)
    assert proposal.status_code == 200, proposal.text
    assert proposal.json() == SLIP_PROPOSAL
    body = {
        "profile": {"unit_size": 25.0},
        "books_add": ["northline"],
        "watchlist": [team("team_nhl_wtb"), team("team_nhl_frh")],
    }
    confirmed = flow.post(CONFIRM, json=body, headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert watched(flow, headers) == [
        ("team_nhl_frh", "Frostholm Glaciers", "nhl"),
        ("team_nhl_wtb", "Winterbourne Lodestars", "nhl"),
    ]
    profile = _profile(flow, headers)
    assert (profile["books_held"], profile["unit_size"], profile["state"]) == (
        ["northline"],
        25.0,
        "unknown",
    )
    today = _today(flow, headers)
    # Two followed teams, one game: one card.
    assert [card["id"] for card in today["cards"]] == [f"watchlist_game:{NHL_TODAY}"]
    assert today["more"]["watchlist"] == 0


def test_an_existing_account_keeps_every_profile_field_it_did_not_send(flow: TestClient) -> None:
    # The Settings entry ("Set up from your bets") brings accounts whose stored values are
    # not the defaults, so a field written without being sent would show here.
    headers = auth_headers(flow, "settled@example.test")
    saved = flow.patch(
        "/v1/me/profile",
        json={"state": "NY", "unit_size": 40.0, "books_held": ["summit"]},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    stored = _profile(flow, headers)
    assert (stored["state"], stored["unit_size"], stored["books_held"]) == ("NY", 40.0, ["summit"])

    teams_only = flow.post(CONFIRM, json={"watchlist": [team("team_nhl_frh")]}, headers=headers)
    assert teams_only.status_code == 200, teams_only.text
    assert _profile(flow, headers) == stored
    assert teams_only.json()["profile"] == stored

    stake_only = flow.post(CONFIRM, json={"profile": {"unit_size": 25.0}}, headers=headers)
    assert stake_only.status_code == 200, stake_only.text
    after = _profile(flow, headers)
    assert (after["state"], after["unit_size"], after["books_held"]) == ("NY", 25.0, ["summit"])
    assert after["version"] == stored["version"] + 1
    assert {k: v for k, v in after.items() if k not in ("unit_size", "version", "updated_at")} == {
        k: v for k, v in stored.items() if k not in ("unit_size", "version", "updated_at")
    }

    books_only = flow.post(CONFIRM, json={"books_add": ["northline"]}, headers=headers)
    assert books_only.status_code == 200, books_only.text
    last = _profile(flow, headers)
    assert (last["state"], last["unit_size"], last["books_held"]) == (
        "NY",
        25.0,
        ["northline", "summit"],
    )
    assert watched(flow, headers) == [("team_nhl_frh", "Frostholm Glaciers", "nhl")]


def _snapshot(app: FastAPI, user_id: str) -> dict[str, Any]:
    with app.state.session_factory() as db:
        counts = {
            table.name: db.scalar(select(func.count()).select_from(table))
            for table in Base.metadata.sorted_tables
        }
        mine = {
            "profile": db.scalars(
                select(ProfileSettings.version).where(ProfileSettings.user_id == user_id)
            ).all(),
            "watchlist": db.scalars(
                select(WatchlistItem.ref_id).where(WatchlistItem.user_id == user_id)
            ).all(),
            "audit": db.scalars(
                select(AuditLog.action).where(AuditLog.user_id == user_id).order_by(AuditLog.id)
            ).all(),
        }
    return {"counts": counts, "mine": mine}


def _user_id(client: TestClient, headers: dict[str, str]) -> str:
    return client.get("/v1/me", headers=headers).json()["id"]  # type: ignore[no-any-return]


def test_proposals_write_nothing(flow: TestClient, flow_app: FastAPI) -> None:
    headers = _new_user_after_import(flow)
    user_id = _user_id(flow, headers)
    set_flags(flow_app, "calculation_provenance")
    before = _snapshot(flow_app, user_id)
    bodies = [{"source": "bets"}, {"source": "slip", "text": SLIP_MATCHED}]
    with statements(flow_app) as seen:
        for body in bodies:
            for params in ({}, {"provenance": "true"}):
                answer = flow.post(PROPOSAL, json=body, params=params, headers=headers)
                assert answer.status_code == 200, answer.text
                # Not an empty answer: something was proposed.
                assert answer.json()["teams"] and answer.json()["unit_size"]["amount"]
                if params:
                    assert "provenance" in answer.json()["unit_size"]
    assert seen and writes(seen) == []
    assert _snapshot(flow_app, user_id) == before

    refused: list[tuple[dict[str, Any], int, str]] = [
        # An unknown team among valid ones, with a valid state.
        (
            {
                "profile": {"state": "NJ"},
                "watchlist": [team("team_mlb_snh"), team("team_nope"), team("team_nhl_frh")],
            },
            404,
            "not_found",
        ),
        ({"books_add": ["northline", "no-such-book"]}, 422, "unknown_sportsbook"),
        ({"watchlist": [team(t["team_id"]) for t in SYNC_TEAMS] + [team("x")]}, 422, ""),
        ({}, 422, "nothing_to_confirm"),
        ({"profile": {}, "books_add": [], "watchlist": []}, 422, "nothing_to_confirm"),
    ]
    for body, status, code in refused:
        answer = flow.post(CONFIRM, json=body, headers=headers)
        assert answer.status_code == status, (body, answer.text)
        if code:
            assert answer.json()["error"]["code"] == code
    assert _snapshot(flow_app, user_id) == before
    _assert_empty_today(flow, headers)


def test_confirm_refused_for_too_many_books_saves_nothing(
    flow: TestClient, flow_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The synthetic provider has six sportsbooks; give it twenty more fictional ones.
    provider = flow_app.state.provider
    shipped = provider.list_sportsbooks()
    extra = [
        shipped[0].model_copy(
            update={"id": f"fixbook{n}", "key": f"fixbook{n}", "name": f"Fix {n}"}
        )
        for n in range(20)
    ]
    monkeypatch.setattr(provider, "list_sportsbooks", lambda: [*shipped, *extra])
    headers = auth_headers(flow, "books@example.test")
    user_id = _user_id(flow, headers)
    keys = [b["key"] for b in flow.get("/v1/sportsbooks").json()]
    assert len(keys) == 26
    held = keys[:19]
    saved = flow.patch("/v1/me/profile", json={"books_held": held}, headers=headers)
    assert saved.status_code == 200, saved.text
    before = _snapshot(flow_app, user_id)
    answer = flow.post(
        CONFIRM,
        json={"profile": {"state": "NJ"}, "books_add": keys[19:21]},
        headers=headers,
    )
    assert answer.status_code == 422, answer.text
    assert answer.json()["error"]["code"] == "too_many_books"
    assert answer.json()["error"]["details"] == {"max_books": 20, "room": 1}
    assert _snapshot(flow_app, user_id) == before


def test_confirm_failing_after_the_profile_write_saves_nothing(
    flow: TestClient, flow_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    from oddvex_api.onboarding import service

    headers = auth_headers(flow, "midway@example.test")
    user_id = _user_id(flow, headers)
    real = service.add_item
    calls = {"n": 0}

    def second_call_fails(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ApiError(409, "watchlist_full", "A watchlist holds at most 200 items.")
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "add_item", second_call_fails)
    body = {
        "profile": {"state": "NJ", "unit_size": 20.0},
        "watchlist": [team("team_mlb_snh"), team("team_nhl_frh"), team("team_soccer_csr")],
    }
    answer = flow.post(CONFIRM, json=body, headers=headers)
    assert answer.status_code == 409, answer.text
    # The profile write and the first team's insert ran before the error.
    assert calls["n"] == 2
    profile = _profile(flow, headers)
    assert (profile["version"], profile["state"], profile["unit_size"]) == (0, "unknown", None)
    with flow_app.state.session_factory() as db:
        assert db.scalar(select(User.id).where(User.id == user_id)) == user_id
        assert db.scalars(select(WatchlistItem).where(WatchlistItem.user_id == user_id)).all() == []
        assert (
            db.scalars(select(ProfileSettings).where(ProfileSettings.user_id == user_id)).all()
            == []
        )
        actions = db.scalars(select(AuditLog.action).where(AuditLog.user_id == user_id)).all()
    assert "profile.update" not in actions and "watchlist.add" not in actions
