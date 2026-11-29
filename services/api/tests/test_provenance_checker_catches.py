"""P0.2: the "Done when" checks catch every kind of wrong provenance.

Each test takes a valid response with ``provenance=true``, changes one thing, and requires
the checker (``provenance_support.failing_paths``: every leaf has provenance and every value
reproduces from it) to fail, on the changed path where there is one.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from .provenance_support import (
    EVENT_UPCOMING,
    Carrier,
    carriers_of,
    failing_paths,
    set_flag_on,
)

PROVENANCE = {"provenance": "true"}


@pytest.fixture
def flagged(client: TestClient) -> TestClient:
    set_flag_on(client)
    return client


@pytest.fixture
def doc(app: FastAPI) -> dict[str, Any]:
    return app.openapi()


def _carriers(
    client: TestClient, doc: dict[str, Any], operation: str, path: str, **params: Any
) -> list[Carrier]:
    response = client.get(path, params={**params, **PROVENANCE})
    assert response.status_code == 200, response.text
    return carriers_of(doc, operation, operation, response.json())


@pytest.fixture
def spread(flagged: TestClient, doc: dict[str, Any]) -> Carrier:
    carriers = _carriers(
        flagged, doc, "get_event_odds", f"/v1/events/{EVENT_UPCOMING}/odds", market="spread"
    )
    odds = next(c for c in carriers if c.model == "EventOddsOut")
    assert failing_paths(doc, odds) == set()
    return odds


@pytest.fixture
def tied(flagged: TestClient, doc: dict[str, Any]) -> Carrier:
    """An event summary whose best home moneyline is a tie between two books (the first
    in provider order is named), found in the synthetic event list."""
    for carrier in _carriers(flagged, doc, "list_events", "/v1/events"):
        quotes = carrier.provenance["inputs"].get("quotes") or []
        homes = [q[3][0][2] for q in quotes if q[1] == "open" and q[3]]
        best = carrier.body.get("best_moneyline") or {}
        if homes and homes.count(max(homes)) > 1 and best.get("home"):
            assert failing_paths(doc, carrier) == set()
            return carrier
    raise AssertionError("no tied best price in the event list")


def _changed(carrier: Carrier, change: Any) -> Carrier:
    copied = copy.deepcopy(carrier)
    change(copied)
    return copied


def test_a_number_changed_by_its_smallest_step_fails_on_that_path_only(
    spread: Carrier, doc: dict[str, Any]
) -> None:
    def nudge(c: Carrier) -> None:
        c.body["holds"][0]["hold"] = round(c.body["holds"][0]["hold"] + 0.000001, 6)

    assert failing_paths(doc, _changed(spread, nudge)) == {"holds[*].hold"}

    def price(c: Carrier) -> None:
        c.body["books"][1]["outcomes"][0]["price"]["american"] += 1

    assert failing_paths(doc, _changed(spread, price)) == {"books[*].outcomes[*].price"}


def test_a_changed_subject_fails(spread: Carrier, tied: Carrier, doc: dict[str, Any]) -> None:
    def book(c: Carrier) -> None:
        c.body["holds"][0]["sportsbook_key"] = c.body["holds"][1]["sportsbook_key"]

    assert failing_paths(doc, _changed(spread, book)) == {"holds[*].sportsbook_key"}
    second = next(
        q[0]
        for q in tied.provenance["inputs"]["quotes"][1:]
        if q[3] and q[3][0][2] == tied.provenance["inputs"]["quotes"][0][3][0][2]
    )

    def other_book_on_the_tie(c: Carrier) -> None:
        c.body["best_moneyline"]["home"]["sportsbook"]["key"] = second

    assert "best_moneyline.home.sportsbook.key" in failing_paths(
        doc, _changed(tied, other_book_on_the_tie)
    )


def test_swapped_or_moved_outcomes_fail(spread: Carrier, doc: dict[str, Any]) -> None:
    def swap(c: Carrier) -> None:
        books = c.body["books"]
        books[0]["outcomes"], books[1]["outcomes"] = books[1]["outcomes"], books[0]["outcomes"]

    assert "books[*].outcomes[*].price" in failing_paths(doc, _changed(spread, swap))

    def move(c: Carrier) -> None:
        books = c.body["books"]
        moved = books[0]["outcomes"].pop()
        books[-1]["outcomes"].append(moved)

    assert "books[*].outcomes[*].price" in failing_paths(doc, _changed(spread, move))


def test_a_changed_input_fails_every_path_that_depends_on_it(
    spread: Carrier, doc: dict[str, Any]
) -> None:
    def quote(c: Carrier) -> None:
        c.provenance["inputs"]["quotes"][1][3][0][2] += 1

    failed = failing_paths(doc, _changed(spread, quote))
    assert {"books[*].outcomes[*].price", "holds[*].hold"} <= failed
    assert "stale_after_seconds" not in failed


def test_a_malformed_object_fails(spread: Carrier, doc: dict[str, Any]) -> None:
    def removed(c: Carrier) -> None:
        del c.provenance["fields"]["consensus.line"]

    assert "consensus.line" in failing_paths(doc, _changed(spread, removed))

    def rebound(c: Carrier) -> None:
        c.provenance["fields"]["consensus.line"] = {"call": 0, "output": "stale_after_seconds"}

    assert "consensus.line" in failing_paths(doc, _changed(spread, rebound))

    def version(c: Carrier) -> None:
        c.provenance["calls"][0]["version"] = 99

    assert "<structure>" in failing_paths(doc, _changed(spread, version))

    def unused_call(c: Carrier) -> None:
        c.provenance["calls"].append(copy.deepcopy(c.provenance["calls"][0]))

    assert "<structure>" in failing_paths(doc, _changed(spread, unused_call))

    def unused_input(c: Carrier) -> None:
        c.provenance["inputs"]["extra"] = [1]

    assert "<structure>" in failing_paths(doc, _changed(spread, unused_input))

    def link(c: Carrier) -> None:
        c.provenance["calls"][1]["links"] = {"quotes": [0, "stale_after_seconds"]}

    assert "<structure>" in failing_paths(doc, _changed(spread, link))

    def marker(c: Carrier) -> None:
        c.provenance["fields"]["consensus.line"] = {"unrecorded": "method_not_recorded"}

    assert "<structure>" in failing_paths(doc, _changed(spread, marker))


@pytest.fixture
def bet(flagged: TestClient, doc: dict[str, Any]) -> Iterator[Carrier]:
    from .conftest import auth_headers

    headers = auth_headers(flagged)
    body = {
        "bet_type": "parlay",
        "legs": [
            {"selection": "A", "market": "moneyline", "odds": -110, "closing_odds": -120},
            {"selection": "B", "market": "moneyline", "odds": 150, "closing_odds": 140},
        ],
        # Large enough that a change in a leg price's sixth decimal place moves the
        # potential payout by more than a cent.
        "stake": 20000,
        "sportsbook": "Kestrel Bets",
        "placed_at": "2026-03-01T12:00:00Z",
    }
    created = flagged.post("/v1/bets", json=body, headers=headers, params=PROVENANCE)
    assert created.status_code == 201, created.text
    (carrier,) = carriers_of(doc, "create_bet", "create_bet", created.json())
    assert failing_paths(doc, carrier) == set()
    yield carrier


def test_a_changed_tracker_input_fails(bet: Carrier, doc: dict[str, Any]) -> None:
    def stake(c: Carrier) -> None:
        c.provenance["inputs"]["bet"]["stake"] = "20000.01"

    failed = failing_paths(doc, _changed(bet, stake))
    assert {"stake", "potential_payout"} <= failed

    def leg_price(c: Carrier) -> None:
        legs = c.provenance["inputs"]["pricing"]["legs"]
        legs[0] = legs[0][:-1] + ("2" if legs[0][-1] != "2" else "3")

    assert "potential_payout" in failing_paths(doc, _changed(bet, leg_price))
