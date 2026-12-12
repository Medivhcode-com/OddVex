"""Synthetic fixtures for Import-First Setup (F14).

Everything is fictional: the seeded synthetic provider (``SyntheticProvider(seed=20260101)``)
at the suite's frozen clock, the mock sync provider's bet history (``sync/mock.py``), and
accounts registered with ``@example.test`` addresses. The mock connection is made inside
:func:`provenance_support.frozen_service_clock`, so the imported bets' times come from the
frozen clock, never from the wall clock.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from oddvex_api.flags import service as flags

from .provenance_support import frozen_service_clock

PROPOSAL = "/v1/me/onboarding/proposal"
CONFIRM = "/v1/me/onboarding/confirm"
FLAGS = ("onboarding", "profile_settings", "today")

#: One slip: book Northline, two teams of one NHL game starting at 21:00, stake 25.
SLIP_MATCHED = "Winterbourne Lodestars ML -120 (vs Frostholm Glaciers)\nStake $25\nBook: Northline"
#: No stake; a sportsbook the provider does not have; one team.
SLIP_UNKNOWN_BOOK = "Harbor City Tides ML -135\nBook: Riverbend"
#: A stake and no team.
SLIP_NO_TEAM = "Over 221.5 -110\nStake $10"
#: 41 lines: F01's ``slip_too_long``.
SLIP_TOO_LONG = "\n".join(f"Harbor City Tides ML -1{10 + i}" for i in range(41))

#: The ten imported bets' stakes, newest first (``sync/mock.py``, first page).
FIXTURE_STAKES = [
    "35.00",
    "20.00",
    "12.00",
    "25.00",
    "15.00",
    "40.00",
    "10.00",
    "30.00",
    "20.00",
    "25.00",
]

#: The proposal of the fixture user after the first mock import, at ``FROZEN_NOW``.
SYNC_TEAMS = [
    {"team_id": "team_soccer_csr", "name": "Castlereach United", "league": "soccer", "bets": 1},
    {"team_id": "team_nba_ngt", "name": "Northgate Gales", "league": "nba", "bets": 1},
    {"team_id": "team_nhl_icf", "name": "Icefall Marmots", "league": "nhl", "bets": 1},
    {"team_id": "team_nfl_thf", "name": "Thornfield Stags", "league": "nfl", "bets": 1},
    {"team_id": "team_mlb_snh", "name": "Sunhaven Skylarks", "league": "mlb", "bets": 1},
    {"team_id": "team_nhl_frh", "name": "Frostholm Glaciers", "league": "nhl", "bets": 1},
    {"team_id": "team_nba_hct", "name": "Harbor City Tides", "league": "nba", "bets": 1},
    {"team_id": "team_soccer_dnh", "name": "Dunhallow Town", "league": "soccer", "bets": 1},
    {"team_id": "team_nhl_stw", "name": "Stonewick Gantries", "league": "nhl", "bets": 1},
    {"team_id": "team_nhl_brb", "name": "Borealis Bay Starlings", "league": "nhl", "bets": 1},
]
STATE_REASON_TEXT = (
    "OddVex does not work out your state from your bets. Choose it yourself, or leave it unknown."
)
UNIT_SIZE_METHOD = (
    "The middle stake of the bets counted (the average of the two middle stakes when the "
    "count is even), rounded to the cent. Your usual stake, not a limit or a recommendation."
)
STATE_UNKNOWN = {
    "current": "unknown",
    "suggested": None,
    "reason": "not_derivable",
    "reason_text": STATE_REASON_TEXT,
}
SYNC_PROPOSAL: dict[str, Any] = {
    "data_mode": "synthetic",
    "as_of": "2026-03-14T19:30:00Z",
    "source": "bets",
    "bets_considered": 10,
    "state": STATE_UNKNOWN,
    "books": [],
    "books_already_held": 0,
    "books_more": 0,
    "unmatched_sportsbooks": [{"name": "Mockingbird Sportsbook (mock)", "bets": 10}],
    "teams": SYNC_TEAMS,
    "teams_already_watched": 0,
    "teams_more": 14,
    "unit_size": {
        "amount": 22.5,
        "sample_size": 10,
        "reason": None,
        "bets_from": "2026-02-21T16:30:00Z",
        "bets_to": "2026-03-12T16:30:00Z",
        "method": UNIT_SIZE_METHOD,
    },
}
SLIP_PROPOSAL: dict[str, Any] = {
    "data_mode": "synthetic",
    "as_of": "2026-03-14T19:30:00Z",
    "source": "slip",
    "bets_considered": 1,
    "state": STATE_UNKNOWN,
    "books": [{"key": "northline", "name": "Northline", "bets": 1}],
    "books_already_held": 0,
    "books_more": 0,
    "unmatched_sportsbooks": [],
    "teams": [
        {"team_id": "team_nhl_wtb", "name": "Winterbourne Lodestars", "league": "nhl", "bets": 1},
        {"team_id": "team_nhl_frh", "name": "Frostholm Glaciers", "league": "nhl", "bets": 1},
    ],
    "teams_already_watched": 0,
    "teams_more": 0,
    "unit_size": {
        "amount": 25.0,
        "sample_size": 1,
        "reason": None,
        "bets_from": None,
        "bets_to": None,
        "method": UNIT_SIZE_METHOD,
    },
}


def set_flags(app: FastAPI, *keys: str, enabled: bool = True) -> None:
    with app.state.session_factory() as db:
        for key in keys or FLAGS:
            flags.set_flag(db, key, enabled)
        db.commit()


def connect_and_import(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    """Connect the mock sportsbook account and run its first import (ten settled bets)."""
    with frozen_service_clock():
        connection = client.post("/v1/sync/connections", json={"provider": "mock"}, headers=headers)
    assert connection.status_code == 201, connection.text
    ran = client.post(f"/v1/sync/connections/{connection.json()['id']}/sync", headers=headers)
    assert ran.status_code == 200, ran.text
    return ran.json()  # type: ignore[no-any-return]


def team(ref_id: str) -> dict[str, str]:
    return {"kind": "team", "ref_id": ref_id}


def watched(client: TestClient, headers: dict[str, str]) -> list[tuple[str, str, str | None]]:
    items = client.get("/v1/watchlist", headers=headers).json()["items"]
    return sorted((i["ref_id"], i["label"], i["league"]) for i in items)


@contextmanager
def statements(app: FastAPI) -> Iterator[list[str]]:
    """Every SQL statement the app's engine sends inside the block, whitespace collapsed."""
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(" ".join(statement.split()))

    engine = app.state.engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


def writes(seen: list[str]) -> list[str]:
    return [s for s in seen if s.split(" ", 1)[0].upper() in ("INSERT", "UPDATE", "DELETE")]
