"""Bet tags (F15): results by tag reproduce from their provenance (P0.2), can be explained
(F07), and none of F15's operations bears a price."""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from oddvex_api.bettags.results import lines_statement
from oddvex_api.quant.errors import QuantError
from oddvex_api.quant.tracker import roi_interval_95
from oddvex_api.suppression.walkers import price_bearing_operations

from .bet_tags_support import account, csv_rows, make_tags_app, set_flags
from .conftest import EXTERNAL_DATABASE_URL
from .provenance_support import carriers_of, failing_paths, leaves
from .test_bet_tags_done_when import write_results_account

F15_OPERATIONS = {
    "list_bet_tags",
    "create_bet_tag",
    "rename_bet_tag",
    "delete_bet_tag",
    "set_bet_tags",
    "list_bet_tag_rules",
    "create_bet_tag_rule",
    "delete_bet_tag_rule",
    "apply_bet_tag_rule",
    "get_bet_tag_results",
    "export_bets_csv",
    "import_bets_csv",
}


def test_results_reproduce_from_their_provenance(make_settings: Any) -> None:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, calculation_provenance=True, tap_to_explain=True)
        acct = account(client)
        write_results_account(acct)
        body = acct.call("GET", "/v1/bet-tags/results", params={"provenance": "true"})
        assert body["provenance"] is not None
        doc = app.openapi()
        carriers = carriers_of(doc, "results", "get_bet_tag_results", body)
        assert len(carriers) == 1
        assert len(leaves(doc, carriers[0])) == 15  # min_settled_bets, 4 subjects, 10 numbers
        assert failing_paths(doc, carriers[0]) == set()
        # Without the parameter the answer has no provenance and the same figures.
        plain = acct.call("GET", "/v1/bet-tags/results")
        assert plain.get("provenance") is None
        assert plain["tags"] == body["tags"]
        # Tap to explain: the server rebuilds the answer and explains one figure.
        explained = acct.call(
            "POST",
            "/v1/bets/explain",
            json={"source": "tag_results", "path": "tags[2].roi_high", "shown": 0.363963},
        )
        assert (explained["method"], explained["output"]) == (
            "tracker.tag_results",
            "tags[*].roi_high",
        )
        assert explained["value"] == 0.363963
        assert explained["summary"] and explained["name"]
        set_flags(app, bet_tags=False)
        acct.call(
            "POST",
            "/v1/bets/explain",
            404,
            json={"source": "tag_results", "path": "tags[2].roi_high", "shown": 0.363963},
        )


def _settled(result: str, stake: str, profit: str, odds: str) -> dict[str, str]:
    payout = Decimal(stake) + Decimal(profit)
    return {
        "status": "settled",
        "result": result,
        "stake": stake,
        "odds_decimal": odds,
        "leg1_odds_decimal": odds,
        "payout": f"{payout:.2f}",
        "profit": profit,
        "settled_at": "2026-02-02T10:00:00.000000Z",
    }


def test_no_spread_shows_no_range(make_settings: Any) -> None:
    """Every bet of a tag returned the same share of its stake: no interval, whether that
    share is exact in decimal (30 losses: -100%) or not (30 wins at -300, stakes of 30.00
    and of 60.00: +33.3...%, where a 28-digit quotient leaves residuals of about 1E-28)."""
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True)
        acct = account(client)
        lost = _settled("lost", "10.00", "-10.00", "2.000000")
        won = [
            _settled("won", "30.00", "10.00", "1.333333"),
            _settled("won", "60.00", "20.00", "1.333333"),
        ]
        rows = [
            {
                "bet_id": f"l{n:02d}",
                "placed_at": f"2026-02-01T10:{n:02d}:00.000000Z",
                "tags": ["All lost"],
                "cells": lost,
            }
            for n in range(30)
        ] + [
            {
                "bet_id": f"w{n:02d}",
                "placed_at": f"2026-02-01T11:{n:02d}:00.000000Z",
                "tags": ["Short price"],
                "cells": won[n % 2],
            }
            for n in range(30)
        ]
        acct.import_csv(csv_rows(rows))
        by_name = {t["id"]: t["name"] for t in acct.tags()}
        answer = acct.call("GET", "/v1/bet-tags/results")["tags"]
        results = {by_name[row["tag_id"]]: row for row in answer}
        expected_roi = {"All lost": -1.0, "Short price": 0.333333}
        for name, row in results.items():
            assert (row["status"], row["roi"], row["interval_status"]) == (
                "ok",
                expected_roi[name],
                "no_spread",
            ), name
            assert row["roi_low"] is None and row["roi_high"] is None, name
            assert (row["clv_status"], row["avg_clv"], row["clv_sample"]) == (
                "not_enough_data",
                None,
                0,
            )


@pytest.mark.parametrize(
    ("stakes", "profits"),
    [
        (["30.00"] * 30, ["10.00"] * 30),
        (["30.00", "60.00"] * 15, ["10.00", "20.00"] * 15),
        (["11.00"] * 30, ["10.00"] * 30),
        (["7.00", "21.00", "0.07"] * 10, ["-3.00", "-9.00", "-0.03"] * 10),
        (["10.00"] * 30, ["-10.00"] * 30),
        (["10.00"] * 30, ["0.00"] * 30),
        (["1E+2", "50", "0.3"], ["1E+1", "5.0", "0.03"]),
    ],
)
def test_one_share_of_stake_has_no_range(stakes: list[str], profits: list[str]) -> None:
    interval = roi_interval_95([Decimal(s) for s in stakes], [Decimal(p) for p in profits])
    assert (interval.low, interval.high) == (None, None)


def test_an_interval_needs_finite_amounts() -> None:
    for bad in ("NaN", "Infinity", "-Infinity"):
        with pytest.raises(QuantError):
            roi_interval_95([Decimal("10.00"), Decimal("10.00")], [Decimal("5.00"), Decimal(bad)])


def test_no_range_is_decided_exactly() -> None:
    """Whatever the ratio, bets that all return it have no range, and one cent off it
    gives a range of positive width."""
    rng = random.Random(15)
    for _ in range(300):
        denominator = rng.randint(1, 97)
        numerator = rng.randint(-denominator, 3 * denominator)
        stakes = [Decimal(denominator * rng.randint(1, 500)) / 100 for _ in range(30)]
        profits = [s * numerator / denominator for s in stakes]
        assert all(p == p.quantize(Decimal("0.01")) for p in profits)
        interval = roi_interval_95(stakes, profits)
        assert (interval.low, interval.high) == (None, None), (numerator, denominator)
        profits[0] += Decimal("0.01")
        nudged = roi_interval_95(stakes, profits)
        assert nudged.low is not None and nudged.high is not None
        assert nudged.high > nudged.roi


def test_no_f15_operation_bears_a_price(make_settings: Any) -> None:
    app = make_tags_app(make_settings)
    document = app.openapi()
    operations = {
        op["operationId"]
        for item in document["paths"].values()
        for op in item.values()
        if isinstance(op, dict)
    }
    assert operations >= F15_OPERATIONS
    assert not price_bearing_operations(document) & F15_OPERATIONS


def test_results_find_links_through_the_users_bets() -> None:
    """The links are reached from the user's settled bets, never filtered by the links'
    own ``user_id`` (a plan PostgreSQL can turn into a rescan of every link per bet)."""
    sql = str(lines_statement("u1").compile(compile_kwargs={"literal_binds": True}))
    assert "bets.user_id = 'u1'" in sql and "bets.status = 'settled'" in sql
    assert "bet_tag_links.user_id" not in sql


@pytest.mark.skipif(not EXTERNAL_DATABASE_URL, reason="the query plan is PostgreSQL's")
def test_results_plan_does_not_rescan_the_users_links(make_settings: Any) -> None:
    """On freshly written tables (no statistics yet), the plan for the results' links does
    not use the index on ``bet_tag_links.user_id``: the stale-statistics plan used it once
    per bet and took 2.3 s at 5,000 bets."""
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True)
        acct = account(client)
        won = _settled("won", "10.00", "10.00", "2.000000")
        for part in range(4):
            rows = [
                {
                    "bet_id": f"p{part}b{n:03d}",
                    "placed_at": f"2026-02-01T{n // 60:02d}:{n % 60:02d}:00.000000Z",
                    "tags": [f"T{(n + k) % 20}" for k in range(5)],
                    "cells": {**won, "sportsbook": "S", "leg1_selection": "x"},
                }
                for n in range(100)
            ]
            acct.import_csv(csv_rows(rows))
        user_id = acct.user_id()
        statement = lines_statement(user_id)
        compiled = statement.compile(app.state.engine, compile_kwargs={"literal_binds": True})
        with app.state.engine.connect() as connection:
            plan = connection.execute(text(f"EXPLAIN (FORMAT JSON) {compiled}")).scalar_one()
        assert "ix_bet_tag_links_user_id" not in str(plan), plan
