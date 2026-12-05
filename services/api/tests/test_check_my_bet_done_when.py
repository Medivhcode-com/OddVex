"""F01 "Done when a fixture set of 50 slips resolves with every leg either matched or
reported as 'cannot price', no leg is priced on an uncertain match, and same-game legs
report 'cannot price' until F26 stage 2."

Every fixture slip is posted through the real route (flag on; archive slips after forced
captures), with no wall clock and no sleep. The oracle is the hand-written expectation in
``data/fixtures/check_my_bet/slips.json``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from typing import Any

import pytest

from oddvex_api.checkbet.matcher import MATCH_REASONS
from oddvex_api.quant.checkbet import check_slip

from .check_my_bet_support import SLIPS, SlipEnv, build_env, oracle_match
from .conftest import FROZEN_NOW, AppFactory


@pytest.fixture
def slip_env(make_app: AppFactory) -> Iterator[SlipEnv]:
    yield from build_env(make_app)


CATEGORIES = {
    "single": 8,
    "parlay": 7,
    "same_game": 6,
    "uncertain": 17,
    "unsupported": 5,
    "archive": 6,
    "noise": 1,
}


def _answer(env: SlipEnv, slip: dict[str, Any]) -> dict[str, Any]:
    response = env.post(slip)
    assert response.status_code == 200, (slip["id"], response.status_code, response.text)
    return response.json()  # type: ignore[no-any-return]


def _match(leg: dict[str, Any]) -> tuple[Any, ...] | None:
    match = leg["match"]
    if match is None:
        return None
    return (match["event_id"], match["market"], match["outcome_key"], match["line"])


# --------------------------------------------------------------------- line 1
def test_fifty_slips_resolve_every_leg_matched_or_cannot_price(slip_env: SlipEnv) -> None:
    assert len(SLIPS) == 50
    assert len({slip["id"] for slip in SLIPS}) == 50
    assert Counter(slip["category"] for slip in SLIPS) == CATEGORIES
    for slip in SLIPS:
        expect = slip["expect"]
        body = _answer(slip_env, slip)
        assert len(body["legs"]) == len(expect["legs"]), slip["id"]
        assert body["ignored_lines"] == expect["ignored_lines"], slip["id"]
        for position, (leg, oracle) in enumerate(zip(body["legs"], expect["legs"], strict=True)):
            where = (slip["id"], position)
            assert leg["position"] == position, where
            assert leg["status"] in ("priced", "cannot_price"), where
            assert (leg["status"], leg["reason"]) == (oracle["status"], oracle["reason"]), (
                where,
                leg["status"],
                leg["reason"],
            )
            assert _match(leg) == oracle_match(oracle), where
            if leg["status"] == "priced":
                assert leg["fair"] is not None and leg["best_overall"] is not None, where
                assert leg["fair"]["books_used"] >= 3, where
                assert leg["reason"] is None and leg["reason_text"] is None, where
            else:
                assert leg["reason_text"], where
        if expect["combined"] is None:
            assert body["combined"] is None, slip["id"]
        else:
            combined = body["combined"]
            assert (combined["status"], combined["reason"]) == (
                expect["combined"]["status"],
                expect["combined"]["reason"],
            ), slip["id"]


# --------------------------------------------------------------------- line 2
def test_no_leg_is_priced_on_an_uncertain_match(slip_env: SlipEnv) -> None:
    seen: Counter[str] = Counter()
    for slip in SLIPS:
        body = _answer(slip_env, slip)
        for leg, oracle in zip(body["legs"], slip["expect"]["legs"], strict=True):
            if oracle["reason"] not in MATCH_REASONS:
                continue
            seen[oracle["reason"]] += 1
            where = (slip["id"], leg["position"], oracle["reason"])
            assert leg["status"] == "cannot_price", where
            assert leg["reason"] == oracle["reason"], where
            assert leg["match"] is None, where
            for name in ("fair", "best_overall", "best_at_your_books", "cost_per_100"):
                assert leg[name] is None, (where, name)
    # Every rule is exercised, the two that most often catch a guess at least twice.
    assert set(seen) == set(MATCH_REASONS), set(MATCH_REASONS) - set(seen)
    assert seen["ambiguous_event"] >= 2 and seen["needs_both_teams"] >= 2


# --------------------------------------------------------------------- line 3
def test_same_game_legs_report_cannot_price(slip_env: SlipEnv) -> None:
    same_game = [slip for slip in SLIPS if slip["category"] == "same_game"]
    assert len(same_game) == 6
    other_game_priced = 0
    for slip in same_game:
        slip_env.provider.odds_reads.clear()
        body = _answer(slip_env, slip)
        reads = dict(slip_env.provider.odds_reads)
        same_events = {
            leg["match"]["event_id"] for leg in body["legs"] if leg["reason"] == "same_game"
        }
        assert same_events, slip["id"]
        for leg, oracle in zip(body["legs"], slip["expect"]["legs"], strict=True):
            where = (slip["id"], leg["position"])
            if oracle["reason"] == "same_game":
                assert (leg["status"], leg["reason"]) == ("cannot_price", "same_game"), where
                assert leg["match"] is not None, where
                for name in ("fair", "best_overall", "best_at_your_books", "cost_per_100"):
                    assert leg[name] is None, (where, name)
            elif leg["match"] is not None:
                assert leg["status"] == "priced", where
                other_game_priced += 1
        # No quote was read for any game a same-game leg is from.
        assert not any(reads.get(event_id) for event_id in same_events), (slip["id"], reads)
        assert (body["combined"]["status"], body["combined"]["reason"]) == (
            "cannot_price",
            "same_game",
        ), slip["id"]
        assert body["log_draft"] is None or body["log_draft"]["bet_type"] == "sgp", slip["id"]
        if body["log_draft"] is None:
            assert "readable_legs" in body["log_draft_missing"] or (
                "leg_prices" in body["log_draft_missing"]
            )
    assert other_game_priced >= 1


def test_the_slip_method_refuses_a_repeated_game_on_its_own() -> None:
    """``check.slip`` refuses same-game legs again, whatever its caller did: the gate is
    enforced twice."""
    clock = {"now": FROZEN_NOW.isoformat().replace("+00:00", "Z")}
    legs = [
        {"event_id": "e1", "games": ["e1"], "offered": -110},
        {"event_id": "e1", "games": ["e1"], "offered": -110},
    ]
    out = check_slip(legs, clock, None, "product_of_legs")
    assert (out["status"], out["reason"]) == ("cannot_price", "same_game")
    prop = [
        {"event_id": "e1", "games": ["e1"], "offered": -110},
        {"event_id": None, "games": ["e1", "e2"], "offered": 120},
    ]
    assert check_slip(prop, clock, None, "product_of_legs")["reason"] == "same_game"
