"""F06: Dollar View and calculation provenance (P0.2), and the boundary check.

The Dollar View cases with both options reproduce from their provenance alone through
P0.2's own tests (``test_provenance_done_when.py`` records them). Here: without
``dollar_view`` provenance names no dollar path; a builder that leaves out a dollar binding
or a dollar member is refused; and the streamed bet list can only end unparseable.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api import board as board_module
from oddvex_api.bets import service as bet_service
from oddvex_api.flags.service import set_flag
from oddvex_api.provenance.collector import Carrier

from .conftest import register
from .provenance_support import DOLLARS, EVENT_UPCOMING

ODDS = f"/v1/events/{EVENT_UPCOMING}/odds"
BOTH = {"provenance": "true", **DOLLARS}


@pytest.fixture
def on(client: TestClient) -> TestClient:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        for key in ("dollar_view", "calculation_provenance"):
            set_flag(db, key, True)
        db.commit()
    return client


def _paths(body: Any) -> list[str]:
    found: list[str] = []
    if isinstance(body, dict):
        if "fields" in body and "calls" in body:
            found.extend(body["fields"])
        for value in body.values():
            found.extend(_paths(value))
    elif isinstance(body, list):
        for item in body:
            found.extend(_paths(item))
    return found


def test_provenance_without_dollar_view_names_no_dollar_path(on: TestClient) -> None:
    alone = on.get(ODDS, params={"provenance": "true"}).json()
    both = on.get(ODDS, params=BOTH).json()
    assert not [p for p in _paths(alone) if "dollars" in p]
    assert {"books[*].outcomes[*].dollars", "consensus.outcomes[*].fair_dollars"} <= set(
        _paths(both)
    )


def test_a_dropped_dollar_binding_is_refused_with_provenance(
    on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = Carrier.calc

    def unbound(self: Carrier, method_id: str, **kwargs: Any) -> Any:
        if method_id == "dollars.book_rows":
            kwargs["bind"] = {
                k: v for k, v in (kwargs.get("bind") or {}).items() if not k.startswith("best")
            }
        return original(self, method_id, **kwargs)

    monkeypatch.setattr(Carrier, "calc", unbound)
    refused = on.get(ODDS, params=BOTH)
    assert refused.status_code == 500
    assert refused.json()["error"]["code"] == "provenance_incomplete"
    # Without provenance nothing is recorded, so the same builder answers.
    assert on.get(ODDS, params=DOLLARS).status_code == 200


def test_a_dropped_dollar_member_is_refused(
    on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = board_module._dollars

    def dropped(restated: Any, output: str, *index: int) -> Any:
        return None if output == "best" else original(restated, output, *index)

    monkeypatch.setattr(board_module, "_dollars", dropped)
    refused = on.get(ODDS, params=DOLLARS)
    assert refused.status_code == 500
    error = refused.json()["error"]
    assert error["code"] == "dollar_view_incomplete"
    assert error["message"] == (
        "The dollar amounts of this answer could not be completed, so none are given."
    )
    # The same request without the parameter is untouched.
    assert on.get(ODDS).status_code == 200


def test_the_streamed_bet_list_ends_unparseable_and_never_partly_restated(
    on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = register(on, "stream@example.test")
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    for odds in (-110, 150, 200):
        made = on.post(
            "/v1/bets",
            json={
                "bet_type": "straight",
                "legs": [{"selection": "Fixture", "market": "moneyline", "odds": odds}],
                "stake": 10,
                "sportsbook": "Northline",
                "placed_at": "2026-03-10T12:00:00Z",
            },
            headers=headers,
        )
        assert made.status_code == 201, made.text
    whole = on.get("/v1/bets", params=DOLLARS, headers=headers)
    assert len(json.loads(whole.content)) == 3

    original = bet_service.bet_out

    def without_leg_dollars(bet: Any, prov: Any = None, dollars: Any = None) -> Any:
        out = original(bet, prov, dollars) if prov is not None else original(bet)
        for leg in out.legs:
            leg.dollars = None
        return out

    monkeypatch.setattr(bet_service, "bet_out", without_leg_dollars)
    broken = on.get("/v1/bets", params=DOLLARS, headers=headers)
    assert broken.status_code == 200
    with pytest.raises(json.JSONDecodeError):
        json.loads(broken.content)
    assert b"dollars" not in broken.content
