"""What one proposal can hold in memory and send (F14), measured on the bounds account:
5,000 bets (the per-account limit), the newest 200 with 20 legs each, every text column at
its length in 4-byte characters, and every bet at a different unknown sportsbook. Only the
100 newest bets and their 2,000 legs can be read; the test measures the peak with
``tracemalloc`` around the proposal builder and the size of the answers on the wire.
"""

from __future__ import annotations

import tracemalloc
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import insert

from oddvex_api.db import Bet, BetLeg, new_id
from oddvex_api.onboarding import proposal
from oddvex_api.onboarding.schemas import OnboardingProposalIn
from oddvex_api.provenance.collector import NO_PROVENANCE

from .conftest import FROZEN_NOW, auth_headers
from .onboarding_support import PROPOSAL, set_flags

WIDE = "\U0001d538"  # 4 bytes in UTF-8
BETS = 5000
WITH_LEGS = 200
LEGS = 20
MAX_PEAK_BYTES = 4 * 1024 * 1024
MAX_ANSWER_BYTES = 16 * 1024
#: Every list full and every name at its length in 4-byte characters (the next test).
MAX_WIDEST_ANSWER_BYTES = 24 * 1024


def _bounds_account(app: FastAPI, user_id: str) -> None:
    bets = []
    legs = []
    for n in range(BETS):
        bet_id = new_id()
        bets.append(
            {
                "id": bet_id,
                "user_id": user_id,
                "bet_type": "parlay",
                "sportsbook": f"{n:05d}" + WIDE * 75,
                "stake": Decimal("999999.99"),
                "odds_decimal": Decimal("2.0"),
                "placed_at": FROZEN_NOW - timedelta(minutes=n + 1),
            }
        )
        if n < WITH_LEGS:
            legs.extend(
                {
                    "id": new_id(),
                    "bet_id": bet_id,
                    "position": p,
                    "selection": WIDE * 200,
                    "market": "moneyline",
                    "event_label": WIDE * 200,
                    "odds_decimal": Decimal("1.5"),
                }
                for p in range(LEGS)
            )
    with app.state.session_factory() as db:
        db.execute(insert(Bet), bets)
        db.execute(insert(BetLeg), legs)
        db.commit()


def test_one_proposal_stays_within_its_memory_and_wire_bounds(
    app: FastAPI, client: TestClient
) -> None:
    set_flags(app, "onboarding", "profile_settings", "calculation_provenance")
    headers = auth_headers(client, "bounds@example.test")
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    _bounds_account(app, user_id)
    # The builder's peak, on the first proposal of the process's lifetime for this
    # provider (the team lexicon and its patterns are built inside it). Measured on SQLite
    # at build time: about 1.25 MB without provenance, 0.99 MB with it.
    with app.state.session_factory() as db:
        tracemalloc.start()
        try:
            answer = proposal.build(
                db,
                app.state.provider,
                NO_PROVENANCE,
                user_id,
                OnboardingProposalIn(source="bets"),
                FROZEN_NOW,
            )
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert answer.bets_considered == 100
    assert len(answer.unmatched_sportsbooks) == 5
    assert peak < MAX_PEAK_BYTES, peak
    # On the wire: measured 2,348 B without provenance and 3,792 B with it.
    for params in ({}, {"provenance": "true"}):
        response = client.post(PROPOSAL, json={"source": "bets"}, params=params, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["unit_size"]["sample_size"] == 100
        assert len(response.content) < MAX_ANSWER_BYTES, len(response.content)


def test_the_widest_answer_stays_within_its_wire_bound(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The design's worst case, every list full and every name at its length: 10 teams with
    100-character names, 20 sportsbooks with 64-character keys and 100-character names, 5
    unmatched names of 80 4-byte characters, and 100 stakes in the provenance."""
    provider = app.state.provider
    shipped_teams = provider.list_teams()
    shipped_books = provider.list_sportsbooks()
    wide_teams = [
        shipped_teams[0].model_copy(
            update={
                "id": f"team_fix_{n:02d}",
                "name": f"Fixture Team {n:02d} " + WIDE * 84,
                "city": f"Fixcity{n:02d}",
                "nickname": f"Fixnick{n:02d}",
                "abbreviation": f"FX{n:02d}",
            }
        )
        for n in range(10)
    ]
    wide_books = [
        shipped_books[0].model_copy(
            update={
                "id": f"wb{n:02d}",
                "key": f"{n:02d}" + "k" * 62,
                "name": f"{n:02d}" + WIDE * 98,
            }
        )
        for n in range(20)
    ]
    teams_by_id = {t.id: t for t in [*shipped_teams, *wide_teams]}
    monkeypatch.setattr(provider, "list_teams", lambda: [*shipped_teams, *wide_teams])
    monkeypatch.setattr(provider, "get_team", lambda team_id: teams_by_id.get(team_id))
    monkeypatch.setattr(provider, "list_sportsbooks", lambda: [*shipped_books, *wide_books])
    assert all(len(t.name) == 100 for t in wide_teams)
    assert all(len(b.key) == 64 and len(b.name) == 100 for b in wide_books)

    set_flags(app, "onboarding", "profile_settings", "calculation_provenance")
    headers = auth_headers(client, "widest@example.test")
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    bets = []
    legs = []
    for n in range(100):
        bet_id = new_id()
        book = wide_books[n].key if n < 20 else f"{n:05d}" + WIDE * 75
        bets.append(
            {
                "id": bet_id,
                "user_id": user_id,
                "bet_type": "single",
                "sportsbook": book,
                "stake": Decimal("999999.99"),
                "odds_decimal": Decimal("2.0"),
                "placed_at": FROZEN_NOW - timedelta(minutes=n + 1),
            }
        )
        if n < 10:
            legs.append(
                {
                    "id": new_id(),
                    "bet_id": bet_id,
                    "position": 0,
                    "selection": wide_teams[n].name,
                    "market": "moneyline",
                    "event_label": wide_teams[n].name,
                    "odds_decimal": Decimal("2.0"),
                }
            )
    with app.state.session_factory() as db:
        db.execute(insert(Bet), bets)
        db.execute(insert(BetLeg), legs)
        db.commit()

    # Measured on SQLite at the repair (2026-12-11): 16,226 B without provenance and
    # 17,670 B with it. The design estimated about 8.2 kB and 10 kB, counting a name of
    # 100 characters as about 100 B; in 4-byte characters it is 400 B.
    sizes = []
    for params in ({}, {"provenance": "true"}):
        response = client.post(PROPOSAL, json={"source": "bets"}, params=params, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert [t["team_id"] for t in body["teams"]] == [t.id for t in wide_teams]
        assert [b["key"] for b in body["books"]] == [b.key for b in wide_books]
        assert len(body["unmatched_sportsbooks"]) == 5
        assert all(len(u["name"]) == 80 for u in body["unmatched_sportsbooks"])
        assert body["unit_size"]["sample_size"] == 100
        sizes.append(len(response.content))
    assert max(sizes) < MAX_WIDEST_ANSWER_BYTES, sizes
