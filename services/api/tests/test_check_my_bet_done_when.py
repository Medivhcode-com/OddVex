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
from typing import Any, get_args

import pytest

from oddvex_api.archive.view import ArchiveView, Coverage
from oddvex_api.checkbet import pricing
from oddvex_api.checkbet.matcher import MATCH_REASONS
from oddvex_api.checkbet.schemas import LegReason
from oddvex_api.quant.checkbet import check_slip

from .check_my_bet_support import SLIPS, SlipEnv, build_env, oracle_match, set_flags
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
#: Every reason a leg can have, in exactly one group, as the service behaves:
#: the matcher's reasons (an uncertain match: no match is kept and nothing is read)...
UNCERTAIN = frozenset(MATCH_REASONS)
#: ...the same-game gate (the leg keeps its match; nothing is read for it)...
SAME_GAME = frozenset({"same_game", "same_game_unknown"})
#: ...the archive cannot prove the leg (nothing is read for it, and the archive path reads
#: no live quote at all)...
ARCHIVE = frozenset({"archive_unavailable", "not_captured", "archive_gap", "archive_pruned"})
#: ...and a certain match whose quotes do not support a price: the quotes are read, every
#: number is null.
PRICING = frozenset(
    {
        "line_not_offered",
        "stale_quotes",
        "no_usable_quote",
        "inconsistent_market",
        "too_few_books",
        "out_of_range",
    }
)
GROUPS = {"uncertain": UNCERTAIN, "same_game": SAME_GAME, "archive": ARCHIVE, "pricing": PRICING}
#: The groups whose legs have no quote read for them.
NOT_READ = UNCERTAIN | SAME_GAME | ARCHIVE
NUMBERS = ("fair", "best_overall", "best_at_your_books", "cost_per_100")

#: Focused slips for what the 50 fixture slips do not give (their counts are stated
#: elsewhere, so the fixture is left as it is): a matched leg beside a player OddVex does
#: not know (``same_game_unknown``); a matched archive leg whose own game the archive
#: cannot prove (in the fixture every archive reason comes with no match); and an archive
#: slip while the archive is off (``archive_unavailable``, posted last).
UNKNOWN_GAME = {
    "id": "focused-same-game-unknown",
    "text": "Winterbourne Lodestars ML -116 (vs Frostholm Glaciers)\n"
    "Corvin Ashdale over 2.5 shots +120",
}
ARCHIVE_OFF = next(slip for slip in SLIPS if slip["id"] == "archive-01")
ARCHIVE_MATCHED = {
    "id": "focused-archive-matched",
    "text": ARCHIVE_OFF["text"].splitlines()[0],
    "placed_at": ARCHIVE_OFF["placed_at"],
}


def test_every_leg_reason_is_in_exactly_one_group() -> None:
    """A reason added to ``LegReason`` later fails here until it is given a group, and so a
    rule below."""
    reasons = get_args(LegReason)
    assert len(set(reasons)) == len(reasons)
    for reason in reasons:
        owners = [name for name, group in GROUPS.items() if reason in group]
        assert len(owners) == 1, (reason, owners)
    assert set().union(*GROUPS.values()) == set(reasons)


def _spy_on_quote_reads(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Every call of ``pricing.read_quotes`` (the only code that reads quotes, on both paths),
    as the match it was given."""
    calls: list[tuple[Any, ...]] = []
    real = pricing.read_quotes

    def spy(match: Any, event: Any, board: Any) -> pricing.Quoted:
        calls.append((match.event_id, match.market, match.outcome_key, match.line))
        return real(match, event, board)

    monkeypatch.setattr(pricing, "read_quotes", spy)
    return calls


def _check_reasons(
    env: SlipEnv, calls: list[tuple[Any, ...]], slip: dict[str, Any], seen: Counter[str]
) -> dict[str, Any]:
    """Post one slip and check every leg with a reason against its group's rule, and that
    exactly the legs that are priced or in the pricing group had their quotes read."""
    calls.clear()
    env.provider.odds_reads.clear()
    body = _answer(env, slip)
    reads = Counter(calls)
    live = dict(env.provider.odds_reads)
    read_legs = [
        leg for leg in body["legs"] if leg["status"] == "priced" or leg["reason"] in PRICING
    ]
    assert reads == Counter(_match(leg) for leg in read_legs), (slip["id"], reads)
    if body["pricing"] == "archive":
        assert live == {}, (slip["id"], live)
    else:
        assert live == Counter(leg["match"]["event_id"] for leg in read_legs), (slip["id"], live)
    for leg in body["legs"]:
        reason = leg["reason"]
        where = (slip["id"], leg["position"], reason)
        if reason is None:
            assert leg["status"] == "priced", where
            continue
        seen[reason] += 1
        assert leg["status"] == "cannot_price", where
        for name in NUMBERS:
            assert leg[name] is None, (where, name)
        if reason in UNCERTAIN:
            assert leg["match"] is None, where
        elif reason in SAME_GAME | PRICING:
            assert leg["match"] is not None, where
        if reason in NOT_READ and leg["match"] is not None:
            assert _match(leg) not in reads, where
            assert leg["match"]["event_id"] not in live, where
        if reason in PRICING:
            key = _match(leg)
            assert key is not None and reads[key] == 1, where
    return body


def test_no_leg_is_priced_on_an_uncertain_match(
    slip_env: SlipEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy_on_quote_reads(monkeypatch)
    seen: Counter[str] = Counter()
    for slip in SLIPS:
        body = _check_reasons(slip_env, calls, slip, seen)
        for leg, oracle in zip(body["legs"], slip["expect"]["legs"], strict=True):
            assert leg["reason"] == oracle["reason"], (slip["id"], leg["position"])
    unknown = _check_reasons(slip_env, calls, UNKNOWN_GAME, seen)
    assert [leg["reason"] for leg in unknown["legs"]] == [
        "same_game_unknown",
        "market_not_supported",
    ]
    # The leg's game is in the covering capture, but its own coverage answers
    # ``archive_pruned`` (as when a prune removes its rows between two reads): the leg keeps
    # its match and nothing is read for it.
    event_id = ARCHIVE_OFF["expect"]["legs"][0]["match"]["event_id"]
    real = ArchiveView.coverage

    def unproven(view: ArchiveView, event: str) -> Coverage:
        found = real(view, event)
        return Coverage("archive_pruned", found.snapshot) if event == event_id else found

    with monkeypatch.context() as patch:
        patch.setattr(ArchiveView, "coverage", unproven)
        pruned = _check_reasons(slip_env, calls, ARCHIVE_MATCHED, seen)
    (leg,) = pruned["legs"]
    assert (leg["reason"], leg["match"]["event_id"]) == ("archive_pruned", event_id)
    set_flags(slip_env.app, snapshot_archive=False)
    off = _check_reasons(slip_env, calls, ARCHIVE_OFF, seen)
    assert {leg["reason"] for leg in off["legs"]} == {"archive_unavailable"}
    # Every reason of the first three groups is seen; the two rules that most often catch a
    # guess at least twice. (The pricing group needs real quotes; the fixture gives three.)
    assert set(NOT_READ) <= set(seen), set(NOT_READ) - set(seen)
    assert seen["ambiguous_event"] >= 2 and seen["needs_both_teams"] >= 2
    assert set(seen) & PRICING >= {"too_few_books", "stale_quotes", "line_not_offered"}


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
