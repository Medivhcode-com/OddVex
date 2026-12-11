"""F07: what ``explain.build`` refuses, the marker answer, the row cap, subjects and the
module's imports. Built directly against ``build`` with synthetic provenance objects, and
through the routes where the route is what is tested."""

from __future__ import annotations

import ast
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.api.schemas import EventOddsOut
from oddvex_api.bets.schemas import BetAnalyticsOut, BetOut, BetSummaryOut
from oddvex_api.explain import build as explain_build
from oddvex_api.explain.build import (
    InvalidProvenance,
    Mismatch,
    UnknownMethodError,
    UnknownPathError,
    build,
)
from oddvex_api.provenance import registry
from oddvex_api.provenance.schemas import ProvenanceOut

from .conftest import auth_headers
from .explain_support import explain_on
from .provenance_support import set_flag_on

NOW = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
QUOTES = [
    ["northline", "open", "2026-03-14T19:28:10Z", [["home", None, -120], ["away", None, 100]]],
    ["cardinal", "open", "2026-03-14T19:29:58Z", [["home", None, -121], ["away", None, 100]]],
    ["kestrel", "open", "2026-03-14T19:29:57Z", [["home", None, -118], ["away", None, 103]]],
]
NAMES = {"northline": "Northline", "cardinal": "Cardinal"}


def _prov(calls: list[dict[str, Any]], fields: dict[str, Any], **inputs: Any) -> ProvenanceOut:
    return ProvenanceOut.model_validate(
        {"as_of": NOW, "inputs": inputs, "calls": calls, "fields": fields}
    )


def _hold() -> ProvenanceOut:
    return _prov(
        [{"method": "odds.hold", "version": 1, "inputs": ["quotes"]}],
        {
            "holds[*].hold": {"call": 0, "output": "holds"},
            "holds[*].sportsbook_key": {"call": 0, "output": "book_keys"},
        },
        quotes=QUOTES,
    )


def _holds() -> list[float]:
    return registry.run("odds.hold", 1, quotes=QUOTES)["holds"]  # type: ignore[no-any-return]


def _explain(prov: ProvenanceOut, model: Any, path: str, shown: Any) -> Any:
    return build(prov, model, path, shown, book_names=NAMES, data_mode="synthetic")


# ------------------------------------------------------------------- the answer
def test_the_hold_example_of_the_design_note() -> None:
    answer = _explain(_hold(), EventOddsOut, "holds[1].hold", _holds()[1])
    assert answer.method == "odds.hold" and answer.version == 1 and answer.name == "Hold"
    assert answer.value == _holds()[1] and answer.value_text == repr(_holds()[1])
    assert [(s.path, s.value) for s in answer.subjects] == [("holds[*].sportsbook_key", "cardinal")]
    assert [row.label for row in answer.inputs[0].rows] == ["Northline", "Cardinal", "kestrel"]
    assert (
        answer.inputs[0].rows[1].value
        == "open, updated 2026-03-14 19:29:58 UTC: home -121; away 100"
    )
    assert [(b.key, b.name) for b in answer.source_books] == [
        ("northline", "Northline"),
        ("cardinal", "Cardinal"),
        ("kestrel", None),
    ]
    assert answer.record is None and answer.stored_at is None and answer.steps == []


# ------------------------------------------------------------------- refusals
@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("holds[1].hold.american", "no figure"),
        ("holds[*].hold.x[1]", "last list level"),
        ("holds[x].hold", "not the path"),
        ("Holds[1].hold", "not the path"),
        ("holds[9].hold", "names no figure"),
        ("holds[1].sportsbook_key", "no figure that can be explained"),
        ("h" * 301, "not the path"),
    ],
)
def test_an_unknown_path_is_refused(path: str, message: str) -> None:
    with pytest.raises(UnknownPathError) as found:
        _explain(_hold(), EventOddsOut, path, 0.04)
    assert message in found.value.message


def test_a_price_member_path_asks_for_the_whole_price() -> None:
    prov = _prov(
        [
            {
                "method": "odds.best_prices",
                "version": 1,
                "inputs": ["quotes", "clock"],
                "args": {"market": "moneyline"},
            }
        ],
        {},
        quotes=QUOTES,
        clock={},
    )
    with pytest.raises(UnknownPathError) as found:
        _explain(prov, EventOddsOut, "best[0].price.implied_probability", 0.5)
    assert found.value.message == "Explain the whole price this figure belongs to."


def test_a_star_that_is_not_the_last_list_level_is_refused() -> None:
    with pytest.raises(UnknownPathError):
        _explain(_hold(), EventOddsOut, "books[*].outcomes[0].price", 0)


def _next(value: Any) -> Any:
    if isinstance(value, float):
        return math.nextafter(value, math.inf)
    return value + 1


def test_a_figure_changed_by_its_smallest_step_is_a_mismatch() -> None:
    with pytest.raises(Mismatch):
        _explain(_hold(), EventOddsOut, "holds[1].hold", _next(_holds()[1]))
    with pytest.raises(Mismatch):
        _explain(_hold(), EventOddsOut, "holds[1].hold", str(_holds()[1]))
    with pytest.raises(Mismatch):
        _explain(_hold(), EventOddsOut, "holds[1].hold", None)


def test_an_unregistered_version_is_refused() -> None:
    prov = _hold()
    prov.calls[0].version = 99
    with pytest.raises(UnknownMethodError):
        _explain(prov, EventOddsOut, "holds[1].hold", _holds()[1])


def test_malformed_inputs_are_refused_not_a_500() -> None:
    prov = _hold()
    prov.inputs["quotes"] = "not quotes"
    with pytest.raises(InvalidProvenance):
        _explain(prov, EventOddsOut, "holds[1].hold", _holds()[1])
    missing = _hold()
    missing.calls[0].inputs = ["quotes", "absent"]
    with pytest.raises(InvalidProvenance):
        _explain(missing, EventOddsOut, "holds[1].hold", _holds()[1])


def _bet_with_links(links: dict[int, dict[str, Any]]) -> ProvenanceOut:
    """A bet's payout through ``tracker.shown_money`` (call 1) linked to a stored settle."""
    calls: list[dict[str, Any]] = [
        {"method": "tracker.settle_single", "version": 1, "inputs": ["settlement"], "as_of": NOW},
        {
            "method": "tracker.shown_money",
            "version": 1,
            "inputs": [],
            "links": {"payout": [0, "payout"], "profit": [0, "profit"]},
        },
    ]
    for index, link in links.items():
        calls[index]["links"] = link
    return _prov(
        calls,
        {"payout": {"call": 1, "output": "payout"}},
        settlement={"stake": "50.00", "price": "1.909091", "result": "won", "cashout_amount": None},
    )


@pytest.mark.parametrize(
    "links",
    [
        {1: {"payout": [1, "payout"], "profit": [0, "profit"]}},  # a self link
        {0: {"x": [1, "payout"]}},  # a forward link
        {0: {"x": [1, "payout"]}, 1: {"payout": [0, "payout"]}},  # a two-call cycle
        {1: {"payout": [7, "payout"]}},  # a call that does not exist
    ],
)
def test_links_that_are_not_backward_are_refused_without_looping(links: dict[int, Any]) -> None:
    with pytest.raises(InvalidProvenance):
        _explain(_bet_with_links(links), BetOut, "payout", 95.45)


def test_a_linked_figure_lists_its_earlier_step() -> None:
    answer = _explain(_bet_with_links({}), BetOut, "payout", 95.45)
    assert answer.method == "tracker.shown_money"
    assert [(s.method, s.output) for s in answer.steps] == [
        ("tracker.settle_single", "payout"),
        ("tracker.settle_single", "profit"),
    ]
    assert answer.steps[0].stored_at == NOW


# ------------------------------------------------------------------ the row cap
def test_an_input_lists_at_most_100_rows_and_counts_the_rest() -> None:
    facts = [
        [
            f"{index:032x}",
            "settled",
            "won",
            "nba",
            "Kestrel Bets",
            "straight",
            "10.00",
            "9.09",
            "1.909091",
            "2026-01-01T00:00:00Z",
            f"2026-02-{1 + index % 28:02d}T00:00:00Z",
            "moneyline",
            None,
        ]
        for index in range(150)
    ]
    out = registry.run("tracker.summary", 1, facts=facts, clv_method="tracker.bet_clv@1")
    prov = _prov(
        [
            {
                "method": "tracker.summary",
                "version": 1,
                "inputs": ["facts"],
                "args": {"clv_method": "tracker.bet_clv@1"},
            }
        ],
        {"totals.staked": {"call": 0, "output": "totals.staked"}},
        facts=facts,
    )
    answer = _explain(prov, BetSummaryOut, "totals.staked", out["totals.staked"])
    assert len(answer.inputs[0].rows) == 100 and answer.inputs[0].more == 50
    assert answer.arguments[0].label == "Method of each bet's CLV"


# --------------------------------------------------------------------- subjects
def test_subjects_follow_the_model_that_declares_them() -> None:
    facts = [
        [
            "a" * 32,
            "settled",
            "won",
            "nba",
            "Kestrel Bets",
            "straight",
            "10.00",
            "9.09",
            "1.909091",
            "2026-01-05T00:00:00Z",
            "2026-01-06T00:00:00Z",
            "moneyline",
            0.02,
        ],
        [
            "b" * 32,
            "settled",
            "lost",
            "nba",
            "Kestrel Bets",
            "straight",
            "10.00",
            "-10.00",
            "2.100000",
            "2026-02-05T00:00:00Z",
            "2026-02-06T00:00:00Z",
            "moneyline",
            None,
        ],
        [
            "c" * 32,
            "settled",
            "won",
            "nba",
            "Kestrel Bets",
            "straight",
            "10.00",
            "8.00",
            "1.800000",
            "2026-03-05T00:00:00Z",
            "2026-03-06T00:00:00Z",
            "moneyline",
            None,
        ],
    ]
    out = registry.run("tracker.analytics", 1, facts=facts)
    prov = _prov(
        [{"method": "tracker.analytics", "version": 1, "inputs": ["facts"]}],
        {path: {"call": 0, "output": path} for path in out},
        facts=facts,
    )
    month = _explain(prov, BetAnalyticsOut, "by_month[2].roi", out["by_month[*].roi"][2])
    assert [(s.path, s.value) for s in month.subjects] == [("by_month[*].key", "2026-03")]
    streak = _explain(prov, BetAnalyticsOut, "current_streak.length", out["current_streak.length"])
    assert [(s.path, s.value) for s in streak.subjects] == [("current_streak.kind", "win")]
    average = _explain(prov, BetAnalyticsOut, "average_stake", out["average_stake"])
    assert average.subjects == []


def test_a_leg_price_gets_its_integer_position() -> None:
    bet = {
        "stake": "50.00",
        "price": "3.75",
        "price_source": "legs",
        "status": "pending",
        "result": None,
        "legs": [[0, "1.500000", None, None, None], [1, "2.500000", None, None, None]],
    }
    out = registry.run("tracker.entered", 1, bet=bet)
    prov = _prov(
        [{"method": "tracker.entered", "version": 1, "inputs": ["bet"]}],
        {
            "legs[*].price": {"call": 0, "output": "leg_prices"},
            "legs[*].position": {"call": 0, "output": "leg_positions"},
        },
        bet=bet,
    )
    answer = _explain(prov, BetOut, "legs[1].price", out["leg_prices"][1])
    assert [(s.path, s.value) for s in answer.subjects] == [("legs[*].position", 1)]
    assert isinstance(answer.subjects[0].value, int)


def test_an_odds_price_gets_its_book_and_outcome() -> None:
    clock = {
        "now": "2026-03-14T19:30:00Z",
        "threshold_status": "upcoming",
        "stale_after_seconds": 900,
        "score_updated_at": None,
    }
    out = registry.run("odds.book_rows", 1, quotes=QUOTES, clock=clock, market="moneyline")
    prov = _prov(
        [
            {
                "method": "odds.book_rows",
                "version": 1,
                "inputs": ["quotes", "clock"],
                "args": {"market": "moneyline"},
            }
        ],
        {
            "books[*].sportsbook.key": {"call": 0, "output": "book_keys"},
            "books[*].is_stale": {"call": 0, "output": "stale"},
            "books[*].outcomes[*].key": {"call": 0, "output": "outcome_keys"},
            "books[*].outcomes[*].is_best": {"call": 0, "output": "is_best"},
            "books[*].outcomes[*].price": {"call": 0, "output": "prices"},
        },
        quotes=QUOTES,
        clock=clock,
    )
    answer = _explain(prov, EventOddsOut, "books[2].outcomes[1].price", out["prices"][2][1])
    subjects = {s.path: s.value for s in answer.subjects}
    assert subjects["books[*].sportsbook.key"] == "kestrel"
    assert subjects["books[*].outcomes[*].key"] == "away"
    assert subjects["books[*].is_stale"] is False
    assert answer.arguments[0].label == "Market" and answer.arguments[0].value == "moneyline"


# ------------------------------------------------------------------ the marker
def test_a_stored_figure_without_a_record_gets_the_marker_answer(client: TestClient) -> None:
    headers = auth_headers(client)
    legacy = client.post(
        "/v1/bets",
        json={
            "bet_type": "straight",
            "legs": [{"selection": "A", "market": "moneyline", "odds": -110}],
            "stake": 50,
            "sportsbook": "Kestrel Bets",
            "placed_at": "2026-03-01T12:00:00Z",
        },
        headers=headers,
    ).json()
    settled = client.post(
        f"/v1/bets/{legacy['id']}/settle",
        json={"result": "won", "settled_at": "2026-03-02T12:00:00Z"},
        headers=headers,
    )
    assert settled.status_code == 200, settled.text
    explain_on(client)
    answer = client.post(
        "/v1/bets/explain",
        json={"source": "bet", "bet_id": legacy["id"], "path": "payout", "shown": 95.45},
        headers=headers,
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["unrecorded"] == "method_not_recorded"
    assert body["method"] is None and body["inputs"] == [] and body["value"] is None
    assert body["summary"][0] == "OddVex did not keep a record of how this figure was worked out."
    assert answer.headers["cache-control"] == "no-store"


def test_the_bets_route_needs_a_bet_id_exactly_for_a_bet(client: TestClient) -> None:
    headers = auth_headers(client)
    set_flag_on(client, "calculation_provenance")
    set_flag_on(client, "tap_to_explain")
    for body in (
        {"source": "bet", "path": "payout", "shown": 1},
        {"source": "summary", "bet_id": "x", "path": "totals.roi", "shown": 1},
    ):
        assert client.post("/v1/bets/explain", json=body, headers=headers).status_code == 422
    missing = client.post(
        "/v1/bets/explain",
        json={"source": "bet", "bet_id": "0" * 32, "path": "payout", "shown": 1},
        headers=headers,
    )
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"
    assert (
        client.post(
            "/v1/bets/explain", json={"source": "summary", "path": "totals.roi", "shown": 1}
        ).status_code
        == 401
    )


def test_analytics_figures_follow_the_analytics_flag(client: TestClient) -> None:
    from oddvex_api.flags.service import set_flag

    headers = auth_headers(client)
    explain_on(client)
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        set_flag(db, "tracker_analytics", False)
        db.commit()
    refused = client.post(
        "/v1/bets/explain",
        json={"source": "analytics", "path": "settled_count", "shown": 0},
        headers=headers,
    )
    assert refused.status_code == 404
    assert refused.json()["error"]["details"] == {"flag": "tracker_analytics"}


# ------------------------------------------------------------------ the imports
_ALLOWED = (
    "__future__",
    "collections",
    "dataclasses",
    "functools",
    "json",
    "logging",
    "re",
    "typing",
    "pydantic",
    "oddvex_api.provenance",
    "oddvex_api.provenance.registry",
    "oddvex_api.provenance.replay",
    "oddvex_api.provenance.bindings",
    "oddvex_api.provenance.schemas",
    "oddvex_api.explain",
    "oddvex_api.explain.paths",
    "oddvex_api.explain.presenters",
    "oddvex_api.explain.texts",
    "oddvex_api.explain.schemas",
)


def _imports(path: Path) -> set[str]:
    package = "oddvex_api.explain"
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.rsplit(".", node.level - 1)[0] if node.level > 1 else package
                base = "oddvex_api" if node.level == 2 else base
                module = f"{base}.{node.module}" if node.module else base
            else:
                module = node.module or ""
            found.add(module)
    return found


def test_build_imports_no_database_provider_cache_app_or_errors() -> None:
    folder = Path(explain_build.__file__).parent
    for name in ("build.py", "paths.py", "presenters.py", "texts.py", "why.py"):
        imports = _imports(folder / name)
        assert all(module.startswith(_ALLOWED) for module in imports), (name, imports)
    schemas = _imports(folder / "schemas.py")
    assert schemas <= {
        "__future__",
        "datetime",
        "typing",
        "pydantic",
        "oddvex_api.provenance.schemas",
        "oddvex_api.schemas",
    }
