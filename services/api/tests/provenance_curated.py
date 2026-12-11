"""Curated test vectors of the P0.2 methods: hand-built inputs for the edge cases, each with
the outputs worked out by hand that matter for it (``expect``, a subset of the outputs).

``scripts/pin_method_vectors.py --vectors`` checks every ``expect`` against the method, then
writes the full outputs to ``tests/provenance_data/vectors/<id>@<version>.json``. The vector
test then requires every later run to give those outputs exactly.
"""

from __future__ import annotations

from typing import Any

NOW = "2026-03-14T19:30:00Z"
FRESH = "2026-03-14T19:29:00Z"
#: 901 s before NOW: stale before the game (threshold 900 s).
OLD = "2026-03-14T19:14:59Z"
#: 61 s after NOW: further in the future than the 60 s clock-skew allowance.
FUTURE = "2026-03-14T19:31:01Z"
UP = {
    "now": NOW,
    "threshold_status": "upcoming",
    "stale_after_seconds": 900,
    "score_updated_at": None,
}
LIVE = {
    "now": NOW,
    "threshold_status": "live",
    "stale_after_seconds": 120,
    "score_updated_at": "2026-03-14T19:29:30Z",
}
FINAL = {
    "now": NOW,
    "threshold_status": "final",
    "stale_after_seconds": 900,
    "score_updated_at": None,
}


def ml(book: str, home: int, away: int, status: str = "open", at: str | None = FRESH) -> list[Any]:
    return [book, status, at, [["home", None, home], ["away", None, away]]]


def spread(book: str, line: float, home: int, away: int, at: str | None = FRESH) -> list[Any]:
    return [book, "open", at, [["home", line, home], ["away", -line, away]]]


def offer(
    book: str, line: float | None, over: int | None, under: int | None, **kw: Any
) -> list[Any]:
    return [book, kw.get("status", "open"), kw.get("at", FRESH), line, over, under]


#: Two books tie at +143 on the home side: the first in provider order wins.
TIE = [ml("northline", 143, -170), ml("kestrel", 143, -165), ml("summit", 140, -168)]
#: A stale book (901 s), a book 61 s in the future, a suspended and a closed book.
MIXED = [
    ml("northline", 150, -180, at=OLD),
    ml("cardinal", 160, -190, at=FUTURE),
    ml("summit", 170, -200, status="suspended"),
    ["oldmill", "closed", FRESH, []],
    ml("kestrel", 130, -150),
    ml("blueharbor", 125, -145),
]
SPREAD = [
    spread("northline", 4.5, -119, 101),
    spread("cardinal", 3.5, -108, -112),
    spread("summit", 3.5, -107, -112),
    spread("blueharbor", 3.5, -106, -117),
    spread("kestrel", 3.5, -106, -108),
    spread("oldmill", 3.5, -108, -118, at="2026-03-14T18:52:45.158Z"),
]
EVEN = [ml("a", -110, -110), ml("b", -110, -110)]
ONE_SIDED = [["a", "open", FRESH, [["home", None, -100]]], ml("b", -100, -120)]
SOCCER = [
    ["a", "open", FRESH, [["home", None, 150], ["away", None, 180], ["draw", None, 230]]],
    ["b", "open", FRESH, [["home", None, 155], ["away", None, 175], ["draw", None, 220]]],
]
LIVE_QUOTES = [
    ml("a", 120, -140, at="2026-03-14T19:29:00Z"),  # before the score change: stale
    ml("b", 110, -130, at="2026-03-14T19:29:45Z"),
    ml("c", 115, -135, at="2026-03-14T19:29:50Z"),
]

OFFERS = [
    offer("northline", 18.5, -110, -110),
    offer("cardinal", 18.5, 105, -125),
    offer("summit", 19.5, 120, -150),
    offer("blueharbor", 18.5, 105, -120),
    offer("kestrel", None, None, None, status="closed"),
]
OFFERS_NO_LINE = [
    offer("a", None, None, None, status="closed"),
    offer("b", 18.5, -110, -110, at=OLD),
]
LOG = [
    ["e1", True, "t_b", 22.0],
    ["e2", False, "t_c", 18.0],
    ["e3", True, "t_b", 18.5],
    ["e4", False, "t_d", 15.0],
    ["e5", True, "t_c", 30.0],
    ["e6", False, "t_b", 12.0],
]
SHORT_LOG = [["e1", True, "t_b", 3.0], ["e2", False, "t_c", 8.0]]


def bet(
    stake: str,
    price: str,
    legs: list[list[Any]],
    *,
    source: str = "legs",
    status: str = "pending",
    result: str | None = None,
) -> dict[str, Any]:
    return {
        "stake": stake,
        "price": price,
        "price_source": source,
        "status": status,
        "result": result,
        "legs": legs,
    }


PARLAY = bet(
    "50.00",
    "4.772728",
    [[0, "1.909091", "1.833333", None, "won"], [1, "2.500000", "2.400000", None, "won"]],
    status="settled",
    result="won",
)
SINGLE = bet("20.00", "2.500000", [[0, "2.500000", None, "3.50", None]])
OLD_ROW = bet("0.00", "1.000000", [[0, "1.000000", "1.000000", None, None]])


def fact(
    i: int,
    status: str,
    result: str | None,
    stake: str,
    profit: str | None,
    price: str,
    placed: str,
    settled: str | None,
    clv: float | None = None,
    **kw: Any,
) -> list[Any]:
    return [
        f"bet{i:02d}",
        status,
        result,
        kw.get("sport", "nba"),
        kw.get("book", "Kestrel Bets"),
        kw.get("type", "straight"),
        stake,
        profit,
        price,
        placed,
        settled,
        kw.get("market", "moneyline"),
        clv,
    ]


FACTS = [
    fact(
        1,
        "settled",
        "won",
        "50.00",
        "45.45",
        "1.909091",
        "2026-02-12T19:30:00Z",
        "2026-02-13T19:30:00Z",
        0.041323,
    ),
    fact(
        2,
        "settled",
        "lost",
        "20.00",
        "-20.00",
        "2.500000",
        "2026-02-14T19:30:00Z",
        "2026-02-15T19:23:00Z",
    ),
    fact(
        3,
        "settled",
        "void",
        "12.25",
        "0.00",
        "2.350000",
        "2026-02-18T19:30:00Z",
        "2026-02-19T19:17:00Z",
        sport="nfl",
    ),
    fact(
        4,
        "settled",
        "won",
        "10.00",
        "60.00",
        "7.000000",
        "2026-03-01T19:30:00Z",
        "2026-03-02T19:01:00Z",
        -0.02,
        type="parlay",
        market="multiple",
    ),
    fact(5, "pending", None, "5.00", None, "4.000000", "2026-03-14T18:30:00Z", None),
]


def _leg(
    odds: Any, event_id: str | None, p: float | None, result: str = "pending"
) -> dict[str, Any]:
    return {
        "odds": odds,
        "odds_format": "american",
        "label": None,
        "event_id": event_id,
        "win_probability": p,
        "result": result,
    }


# ------------------------------------------------------------- F03 helpers
_KEYS = [[b, b] for b in ("northline", "cardinal", "summit", "blueharbor", "kestrel", "oldmill")]


def _placed_leg(
    market: str, outcome_key: str, line: float | None, price: str, quotes: list[Any]
) -> dict[str, Any]:
    return {
        "market": market,
        "outcome_key": outcome_key,
        "line": line,
        "price": price,
        "coverage_reason": None,
        "quotes": quotes,
        "clock": UP,
    }


def _week_bet(
    bet_id: str,
    stake: str,
    profit: str | None,
    price: str,
    placement: list[Any] | None,
    close: list[Any] | None,
) -> dict[str, Any]:
    """A straight moneyline bet on home; no close quotes means the game has not closed."""
    return {
        "id": bet_id,
        "bet_type": "straight",
        "status": "pending" if profit is None else "settled",
        "result": None if profit is None else ("won" if not profit.startswith("-") else "lost"),
        "stake": stake,
        "profit": profit,
        "price": price,
        "placement_reason": None if placement is not None else "leg_not_structured",
        "close_reason": None if close is not None else "not_closed",
        "leg": {"market": "moneyline", "outcome_key": "home", "line": None},
        "placement": None if placement is None else {"quotes": placement, "clock": UP},
        "close": None if close is None else {"quotes": close, "clock": UP},
    }


def _week_result(bet_id: str, stake: str, profit: str) -> dict[str, Any]:
    """A settled bet the archive was not asked about (results only)."""
    return {
        **_week_bet(bet_id, stake, profit, "2.000000", None, None),
        "placement_reason": "leg_not_structured",
        "close_reason": "leg_not_structured",
    }


def _week(bets: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "bets": bets,
        "book_ids": ["northline", "summit"],
        "sportsbooks": _KEYS,
        "max_bets": 200,
        "max_gap_seconds": 840,
    }


CURATED: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {
    "event.score": [
        ({"event": {"status": "upcoming", "score": None}}, {"home": None, "away": None}),
        ({"event": {"status": "live", "score": [3, 4]}}, {"home": 3, "away": 4}),
        ({"event": {"status": "final", "score": [101, 99]}}, {"home": 101, "away": 99}),
        ({"event": {"status": "final", "score": [0, 0]}}, {"home": 0, "away": 0}),
        ({"event": {"status": "live", "score": [7, 7]}}, {"home": 7, "away": 7}),
    ],
    "odds.best_moneyline": [
        (
            {"event": {"status": "upcoming", "score": None}, "quotes": TIE, "clock": UP},
            {"home_book": "northline", "away_book": "kestrel", "draw": None},
        ),
        (
            {"event": {"status": "final", "score": [1, 2]}, "quotes": TIE, "clock": FINAL},
            {"home": None, "away": None, "draw": None, "home_book": None},
        ),
        (
            {"event": {"status": "upcoming", "score": None}, "quotes": MIXED, "clock": UP},
            {"home_book": "kestrel", "away_book": "blueharbor"},
        ),
        (
            {"event": {"status": "upcoming", "score": None}, "quotes": SOCCER, "clock": UP},
            {"home_book": "b", "away_book": "a", "draw_book": "a"},
        ),
        (
            {"event": {"status": "live", "score": [1, 0]}, "quotes": LIVE_QUOTES, "clock": LIVE},
            {"home_book": "c", "away_book": "b"},
        ),
        (
            {"event": {"status": "upcoming", "score": None}, "quotes": ONE_SIDED, "clock": UP},
            {"home_book": "b"},
        ),
    ],
    "odds.stale_after": [
        ({"clock": UP}, {"stale_after_seconds": 900}),
        ({"clock": LIVE}, {"stale_after_seconds": 120}),
        ({"clock": FINAL}, {"stale_after_seconds": 900}),
        ({"clock": {**UP, "stale_after_seconds": 600}}, {"stale_after_seconds": 600}),
        ({"clock": {**LIVE, "stale_after_seconds": 45}}, {"stale_after_seconds": 45}),
    ],
    "odds.book_rows": [
        (
            {"quotes": SPREAD, "clock": UP, "market": "spread"},
            {
                "book_keys": [
                    "northline",
                    "cardinal",
                    "summit",
                    "blueharbor",
                    "kestrel",
                    "oldmill",
                ],
                "stale": [False, False, False, False, False, True],
            },
        ),
        (
            {"quotes": MIXED, "clock": UP, "market": "moneyline"},
            {"stale": [True, True, False, False, False, False]},
        ),
        (
            {"quotes": TIE, "clock": UP, "market": "moneyline"},
            {"is_best": [[True, False], [True, True], [False, False]]},
        ),
        (
            {"quotes": ONE_SIDED, "clock": UP, "market": "moneyline"},
            {"outcome_keys": [["home"], ["home", "away"]]},
        ),
        (
            {"quotes": LIVE_QUOTES, "clock": LIVE, "market": "moneyline"},
            {"stale": [True, False, False]},
        ),
    ],
    "odds.consensus_line": [
        ({"quotes": SPREAD, "clock": UP, "market": "spread"}, {"line": 3.5}),
        (
            {
                "quotes": [spread("a", 3.5, -110, -110), spread("b", 4.5, -110, -110)],
                "clock": UP,
                "market": "spread",
            },
            {"line": 3.5},
        ),
        ({"quotes": TIE, "clock": UP, "market": "moneyline"}, {"line": None}),
        (
            {"quotes": [spread("a", 3.5, -110, -110, at=OLD)], "clock": UP, "market": "spread"},
            {"line": None},
        ),
        (
            {
                "quotes": [
                    spread("a", 2.5, -110, -110),
                    spread("b", 4.5, -110, -110),
                    spread("c", 3.0, -110, -110),
                ],
                "clock": UP,
                "market": "spread",
            },
            {"line": 3.0},
        ),
    ],
    "odds.consensus_probability": [
        (
            {"quotes": EVEN, "clock": UP, "market": "moneyline"},
            {"books_used": 2, "outcome_keys": ["home", "away"], "probabilities": [0.5, 0.5]},
        ),
        (
            {"quotes": SPREAD, "clock": UP, "market": "spread"},
            {"books_used": 4, "probabilities": [0.494071, 0.505929]},
        ),
        ({"quotes": MIXED, "clock": UP, "market": "moneyline"}, {"books_used": 2}),
        (
            {"quotes": SOCCER, "clock": UP, "market": "moneyline"},
            {"outcome_keys": ["home", "away", "draw"]},
        ),
        ({"quotes": LIVE_QUOTES, "clock": LIVE, "market": "moneyline"}, {"books_used": 2}),
    ],
    "odds.hold": [
        ({"quotes": EVEN}, {"book_keys": ["a", "b"], "holds": [0.045455, 0.045455]}),
        (
            {"quotes": MIXED},
            {"book_keys": ["northline", "cardinal", "summit", "kestrel", "blueharbor"]},
        ),
        ({"quotes": ONE_SIDED}, {"book_keys": ["b"]}),
        ({"quotes": [ml("a", 100, -100)]}, {"holds": [0.0]}),
        ({"quotes": SOCCER}, {"book_keys": ["a", "b"]}),
    ],
    "odds.best_prices": [
        (
            {"quotes": TIE, "clock": UP, "market": "moneyline"},
            {"outcome_keys": ["home", "away"], "book_keys": ["northline", "kestrel"]},
        ),
        (
            {"quotes": SPREAD, "clock": UP, "market": "spread"},
            {"book_keys": ["blueharbor", "kestrel"], "lines": [3.5, -3.5]},
        ),
        (
            {"quotes": MIXED, "clock": UP, "market": "moneyline"},
            {"book_keys": ["kestrel", "blueharbor"]},
        ),
        (
            {"quotes": [], "clock": UP, "market": "moneyline"},
            {"outcome_keys": [], "book_keys": [], "prices": [], "lines": []},
        ),
        ({"quotes": SOCCER, "clock": UP, "market": "moneyline"}, {"book_keys": ["b", "a", "a"]}),
    ],
    "history.points": [
        ({"series": []}, {"book_keys": [], "prices": []}),
        (
            {"series": [["a", "home", [["2026-03-13T19:30:00Z", None, -110]]]]},
            {
                "prices": [
                    [
                        {
                            "american": -110,
                            "decimal": 1.9091,
                            "fractional": "10/11",
                            "implied_probability": 0.52381,
                        }
                    ]
                ]
            },
        ),
        (
            {"series": [["a", "home", []], ["a", "away", [["2026-03-13T19:30:00Z", -3.5, 100]]]]},
            {"lines": [[], [-3.5]], "timestamps": [[], ["2026-03-13T19:30:00Z"]]},
        ),
        (
            {
                "series": [
                    [
                        "b",
                        "over",
                        [
                            ["2026-03-13T19:30:00Z", 211.5, -100],
                            ["2026-03-14T19:30:00Z", 212.5, 105],
                        ],
                    ]
                ]
            },
            {"lines": [[211.5, 212.5]]},
        ),
        (
            {"series": [["a", "home", [["2026-03-13T19:30:00.123456Z", None, 300]]]]},
            {"timestamps": [["2026-03-13T19:30:00.123456Z"]]},
        ),
    ],
    "value.best_vs_consensus": [
        # Best +130 at a; consensus of b and c (each 0.5 no-vig): 0.5. Edge 0.5 x 2.3 - 1.
        (
            {
                "quotes": [ml("a", 130, -150), ml("b", -110, -110), ml("c", -105, -105)],
                "clock": UP,
                "market": "moneyline",
                "line": None,
                "keys": "home|away",
                "outcome": "home",
            },
            {
                "book_key": "a",
                "consensus_probability": 0.5,
                "books_in_consensus": 2,
                "edge": 0.15,
                "breakeven_probability": 0.434783,
            },
        ),
        (
            {
                "quotes": [
                    ml("a", 130, -150),
                    ml("b", 130, -150),
                    ml("c", -110, -110),
                    ml("d", -110, -110),
                ],
                "clock": UP,
                "market": "moneyline",
                "line": None,
                "keys": "home|away",
                "outcome": "home",
            },
            {"book_key": "a", "books_in_consensus": 3},
        ),
        (
            {
                "quotes": SPREAD,
                "clock": UP,
                "market": "spread",
                "line": 3.5,
                "keys": "home|away",
                "outcome": "home",
            },
            {"book_key": "blueharbor", "line": 3.5},
        ),
        (
            {
                "quotes": SPREAD,
                "clock": UP,
                "market": "spread",
                "line": 3.5,
                "keys": "home|away",
                "outcome": "away",
            },
            {"book_key": "kestrel", "line": -3.5},
        ),
        (
            {
                "quotes": [ml("a", 200, -250), ml("b", 120, -140), ml("c", 115, -135)],
                "clock": {**UP, "stale_after_seconds": 600},
                "market": "moneyline",
                "line": None,
                "keys": "home|away",
                "outcome": "home",
            },
            {"book_key": "a", "stale_after_seconds": 600},
        ),
    ],
    "prop.offer_rows": [
        (
            {"offers": OFFERS, "clock": UP},
            {
                "best_over_marks": [False, True, False, True, False],
                "best_under_marks": [True, False, False, False, False],
                "lines": [18.5, 18.5, 19.5, 18.5, None],
            },
        ),
        ({"offers": OFFERS_NO_LINE, "clock": UP}, {"stale": [False, True]}),
        ({"offers": [], "clock": UP}, {"book_keys": []}),
        ({"offers": [offer("a", 18.5, -110, None)], "clock": UP}, {"under": [None]}),
        ({"offers": OFFERS, "clock": LIVE}, {"stale": [True, True, True, True, False]}),
    ],
    "prop.consensus_line": [
        ({"offers": OFFERS, "clock": UP}, {"line": 18.5}),
        ({"offers": OFFERS_NO_LINE, "clock": UP}, {"line": None}),
        (
            {"offers": [offer("a", 17.5, -110, -110), offer("b", 19.5, -110, -110)], "clock": UP},
            {"line": 17.5},
        ),
        ({"offers": [], "clock": UP}, {"line": None}),
        ({"offers": [offer("a", 20.5, -110, -110)], "clock": UP}, {"line": 20.5}),
    ],
    "prop.best_prices": [
        ({"offers": OFFERS, "clock": UP}, {"over_book": "cardinal", "under_book": "northline"}),
        ({"offers": OFFERS_NO_LINE, "clock": UP}, {"over": None, "under": None, "over_book": None}),
        (
            {"offers": [offer("a", 18.5, 100, -120), offer("b", 18.5, 100, -130)], "clock": UP},
            {"over_book": "a", "under_book": "a"},
        ),
        (
            {"offers": [offer("a", 18.5, None, -120)], "clock": UP},
            {"over": None, "under_book": "a"},
        ),
        ({"offers": [], "clock": UP}, {"over": None, "under": None}),
    ],
    "prop.game_log": [
        (
            {"log": LOG, "window": "5", "split": "all", "opponent": None},
            {"event_ids": ["e1", "e2", "e3", "e4", "e5"]},
        ),
        (
            {"log": LOG, "window": "10", "split": "home", "opponent": None},
            {"event_ids": ["e1", "e3", "e5"]},
        ),
        (
            {"log": LOG, "window": "season", "split": "away", "opponent": None},
            {"values": [18.0, 15.0, 12.0]},
        ),
        (
            {"log": LOG, "window": "season", "split": "vs_opponent", "opponent": "t_b"},
            {"event_ids": ["e1", "e3", "e6"]},
        ),
        ({"log": [], "window": "10", "split": "all", "opponent": None}, {"event_ids": []}),
    ],
    "prop.grading_line": [
        ({"offers": OFFERS, "clock": UP, "log": LOG}, {"line": 18.5}),
        # No usable line: the season median of LOG is 18.25, truncated to 18, plus 0.5.
        ({"offers": OFFERS_NO_LINE, "clock": UP, "log": LOG}, {"line": 18.5}),
        ({"offers": [], "clock": UP, "log": SHORT_LOG}, {"line": 5.5}),
        ({"offers": [], "clock": UP, "log": []}, {"line": 0.5}),
        ({"offers": [offer("a", 20.5, -110, -110)], "clock": UP, "log": LOG}, {"line": 20.5}),
    ],
    "prop.hit_rate": [
        # Line 18.5 over LOG's last 5: 22, 18, 18.5, 15, 30: over 2, under 2, push 1.
        (
            {
                "offers": OFFERS,
                "clock": UP,
                "log": LOG,
                "window": "5",
                "split": "all",
                "opponent": None,
            },
            {"over_count": 2, "under_count": 2, "pushes": 1, "sample_size": 4, "rate": 0.5},
        ),
        (
            {
                "offers": OFFERS_NO_LINE,
                "clock": UP,
                "log": LOG,
                "window": "season",
                "split": "all",
                "opponent": None,
            },
            {"sample_size": 5, "pushes": 1},
        ),
        (
            {
                "offers": [],
                "clock": UP,
                "log": [],
                "window": "10",
                "split": "all",
                "opponent": None,
            },
            {"sample_size": 0, "rate": None, "ci_low": None},
        ),
        (
            {
                "offers": OFFERS,
                "clock": UP,
                "log": LOG,
                "window": "10",
                "split": "home",
                "opponent": None,
            },
            {"over_count": 2, "pushes": 1},
        ),
        (
            {
                "offers": OFFERS,
                "clock": UP,
                "log": SHORT_LOG,
                "window": "10",
                "split": "all",
                "opponent": None,
            },
            {"over_count": 0, "under_count": 2, "rate": 0.0},
        ),
    ],
    "prop.averages": [
        (
            {"log": LOG, "window": "5", "split": "all", "opponent": "t_b"},
            {"window": 20.7, "season": 19.25, "home": 23.5, "away": 15.0, "vs_opponent": 17.5},
        ),
        (
            {"log": [], "window": "10", "split": "all", "opponent": None},
            {"window": None, "season": None, "vs_opponent": None},
        ),
        (
            {"log": SHORT_LOG, "window": "10", "split": "away", "opponent": None},
            {"window": 8.0, "home": 3.0},
        ),
        (
            {"log": LOG, "window": "season", "split": "vs_opponent", "opponent": "t_c"},
            {"window": 24.0, "vs_opponent": 24.0},
        ),
        ({"log": LOG, "window": "20", "split": "home", "opponent": "t_x"}, {"vs_opponent": None}),
    ],
    "prop.board_hit_rate": [
        (
            {"offers": OFFERS, "clock": UP, "recent_values": [22.0, 18.0, 18.5, 15.0, 30.0]},
            {"rate": 0.5, "over_count": 2, "sample_size": 4},
        ),
        (
            {"offers": OFFERS_NO_LINE, "clock": UP, "recent_values": [22.0]},
            {"rate": None, "over_count": 0, "sample_size": 0},
        ),
        (
            {"offers": OFFERS, "clock": UP, "recent_values": []},
            {"rate": None, "over_count": 0, "sample_size": 0},
        ),
        (
            {"offers": OFFERS, "clock": UP, "recent_values": [19.0, 20.0, 21.0]},
            {"rate": 1.0, "over_count": 3},
        ),
        (
            {"offers": OFFERS, "clock": UP, "recent_values": [18.5]},
            {"rate": None, "sample_size": 0},
        ),
    ],
    "tracker.entered": [
        ({"bet": PARLAY}, {"stake": 50.0, "leg_positions": [0, 1]}),
        ({"bet": SINGLE}, {"leg_lines": [3.5], "leg_closing_prices": [None]}),
        ({"bet": OLD_ROW}, {"stake": 0.0}),
        ({"bet": bet("1.00", "2.000000", [])}, {"leg_positions": [], "leg_prices": []}),
        (
            {"bet": bet("999999.99", "2.000000", [[0, "2.000000", None, "-221.25", None]])},
            {"stake": 999999.99, "leg_lines": [-221.25]},
        ),
    ],
    "tracker.parlay_price": [
        # 1.909091 x 2.5 = 4.7727275, rounded half up to 6 places.
        ({"pricing": {"legs": ["1.909091", "2.500000"]}}, {"odds_decimal": "4.772728"}),
        ({"pricing": {"legs": ["2.000000"]}}, {"odds_decimal": "2.000000"}),
        ({"pricing": {"legs": ["1.000001", "1.000001"]}}, {"odds_decimal": "1.000002"}),
        ({"pricing": {"legs": ["1.5", "1.5", "1.5"]}}, {"odds_decimal": "3.375000"}),
        (
            {"pricing": {"legs": ["99999.000000", "100000.000000"]}},
            {"odds_decimal": "9999900000.000000"},
        ),
    ],
    "tracker.shown_price": [
        ({"price": "4.772728"}, {"decimal4": 4.7727}),
        (
            {"price": "2.000000"},
            {
                "price": {
                    "american": 100,
                    "decimal": 2.0,
                    "fractional": "1/1",
                    "implied_probability": 0.5,
                }
            },
        ),
        ({"price": "1.000000"}, {"decimal4": 1.0}),
        ({"price": "1.909091"}, {"decimal4": 1.9091}),
        ({"price": "9999999999.999999"}, {"decimal4": 10000000000.0}),
    ],
    "tracker.potential": [
        # 50 x 4.772728 = 238.6364, to the cent 238.64.
        ({"bet": PARLAY, "price": "4.772728"}, {"payout": 238.64, "profit": 188.64}),
        ({"bet": SINGLE, "price": "2.500000"}, {"payout": 50.0, "profit": 30.0}),
        ({"bet": OLD_ROW, "price": "1.000000"}, {"payout": 0.0, "profit": 0.0}),
        ({"bet": bet("0.01", "1.010000", []), "price": "1.010000"}, {"payout": 0.01}),
        ({"bet": bet("10.00", "1.005000", []), "price": "1.005000"}, {"payout": 10.05}),
    ],
    "tracker.unsettled": [
        ({"bet": SINGLE}, {"payout": None, "profit": None}),
        ({"bet": PARLAY}, {"payout": None, "profit": None}),
        ({"bet": OLD_ROW}, {"payout": None, "profit": None}),
        ({"bet": bet("1.00", "2.000000", [])}, {"payout": None, "profit": None}),
        (
            {"bet": bet("1.00", "2.000000", [], status="settled", result="won")},
            {"payout": None, "profit": None},
        ),
    ],
    "tracker.settle_single": [
        (
            {
                "settlement": {
                    "stake": "50.00",
                    "price": "1.909091",
                    "result": "won",
                    "cashout_amount": None,
                }
            },
            {"result": "won", "payout": "95.45", "profit": "45.45"},
        ),
        (
            {
                "settlement": {
                    "stake": "20.00",
                    "price": "2.500000",
                    "result": "lost",
                    "cashout_amount": None,
                }
            },
            {"payout": "0.00", "profit": "-20.00"},
        ),
        (
            {
                "settlement": {
                    "stake": "15.50",
                    "price": "1.952381",
                    "result": "push",
                    "cashout_amount": None,
                }
            },
            {"payout": "15.50", "profit": "0.00"},
        ),
        # Half won: half the stake at the price, half returned: 20 x 1.869565 + 20.
        (
            {
                "settlement": {
                    "stake": "40.00",
                    "price": "1.869565",
                    "result": "half_won",
                    "cashout_amount": None,
                }
            },
            {"payout": "57.39", "profit": "17.39"},
        ),
        (
            {
                "settlement": {
                    "stake": "30.00",
                    "price": "3.100000",
                    "result": "cashout",
                    "cashout_amount": "31.4",
                }
            },
            {"payout": "31.40", "profit": "1.40"},
        ),
        (
            {
                "settlement": {
                    "stake": "40.00",
                    "price": "1.869565",
                    "result": "half_lost",
                    "cashout_amount": None,
                }
            },
            {"payout": "20.00", "profit": "-20.00"},
        ),
    ],
    "tracker.settle_parlay": [
        # 50 x 1.909091 x 2.5 = 238.636375: 238.64 (paid on the unrounded product).
        (
            {"settlement": {"stake": "50.00", "legs": [["1.909091", "won"], ["2.500000", "won"]]}},
            {"result": "won", "payout": "238.64", "profit": "188.64"},
        ),
        (
            {
                "settlement": {
                    "stake": "50.00",
                    "legs": [["1.909091", "won"], ["2.500000", "push"], ["1.500000", "void"]],
                }
            },
            {"result": "won", "payout": "95.45"},
        ),
        (
            {"settlement": {"stake": "10.00", "legs": [["1.909091", "won"], ["2.500000", "lost"]]}},
            {"result": "lost", "payout": "0.00", "profit": "-10.00"},
        ),
        (
            {
                "settlement": {
                    "stake": "10.00",
                    "legs": [["1.909091", "push"], ["2.500000", "void"]],
                }
            },
            {"result": "push", "payout": "10.00"},
        ),
        (
            {
                "settlement": {
                    "stake": "10.00",
                    "legs": [["2.000000", "half_won"], ["2.000000", "won"]],
                }
            },
            {"result": "half_won", "payout": "30.00"},
        ),
    ],
    "tracker.imported_settlement": [
        (
            {"settlement": {"stake": "50.00", "payout": "95.454", "result": "won"}},
            {"payout": "95.45", "profit": "45.45"},
        ),
        (
            {"settlement": {"stake": "20.00", "payout": "0", "result": "lost"}},
            {"payout": "0.00", "profit": "-20.00"},
        ),
        (
            {"settlement": {"stake": "10.00", "payout": "10.005", "result": "push"}},
            {"payout": "10.01", "profit": "0.01"},
        ),
        (
            {"settlement": {"stake": "10.00", "payout": "10", "result": "push"}},
            {"result": "push", "profit": "0.00"},
        ),
        (
            {"settlement": {"stake": "999999.99", "payout": "999999990000.00", "result": "won"}},
            {"profit": "999998990000.01"},
        ),
    ],
    "tracker.shown_money": [
        ({"payout": "238.64", "profit": "188.64"}, {"payout": 238.64, "profit": 188.64}),
        ({"payout": "0.00", "profit": "-20.00"}, {"payout": 0.0, "profit": -20.0}),
        (
            {"payout": "999999990000.00", "profit": "999998990000.01"},
            {"payout": 999999990000.0, "profit": 999998990000.01},
        ),
        ({"payout": "15.50", "profit": "0.00"}, {"profit": 0.0}),
        ({"payout": "31.40", "profit": "1.40"}, {"payout": 31.4}),
    ],
    "tracker.bet_clv": [
        # 4.7727275 / 4.3999992 - 1 = 0.084711.
        ({"bet": PARLAY}, {"clv": 0.084711}),
        ({"bet": SINGLE}, {"clv": None}),
        ({"bet": OLD_ROW}, {"clv": None}),
        ({"bet": bet("1.00", "2.000000", [])}, {"clv": None}),
        (
            {"bet": bet("1.00", "2.100000", [[0, "2.100000", "2.000000", None, None]])},
            {"clv": 0.05},
        ),
    ],
    "tracker.leg_clv": [
        ({"bet": PARLAY}, {"clvs": [0.041323, 0.041667]}),
        ({"bet": SINGLE}, {"clvs": [None]}),
        ({"bet": bet("1.00", "2.000000", [])}, {"clvs": []}),
        (
            {"bet": bet("1.00", "2.100000", [[0, "2.100000", "2.000000", None, None]])},
            {"clvs": [0.05]},
        ),
        (
            {
                "bet": bet(
                    "1.00",
                    "4.0",
                    [[0, "2.000000", "2.100000", None, None], [1, "2.000000", None, None, None]],
                )
            },
            {"clvs": [-0.047619, None]},
        ),
    ],
    "tracker.summary": [
        (
            {"facts": FACTS, "clv_method": "tracker.bet_clv@1"},
            {
                "totals.staked": 80.0,
                "totals.profit": 85.45,
                "totals.wins": 2,
                "totals.losses": 1,
                "totals.pushes": 1,
                "totals.pending_count": 1,
                "totals.pending_exposure": 5.0,
                "totals.clv_sample": 2,
                "totals.settled_count": 4,
            },
        ),
        (
            {"facts": [], "clv_method": "tracker.bet_clv@1"},
            {
                "totals.staked": 0.0,
                "totals.roi": None,
                "totals.avg_clv": None,
                "timeline[*].date": [],
            },
        ),
        (
            {"facts": FACTS[:1], "clv_method": "tracker.bet_clv@1"},
            {
                "totals.roi": 0.909,
                "timeline[*].date": ["2026-02-13"],
                "timeline[*].cumulative_profit": [45.45],
            },
        ),
        (
            {"facts": FACTS[4:], "clv_method": "tracker.bet_clv@1"},
            {"totals.pending_count": 1, "totals.settled_count": 0},
        ),
        (
            {"facts": FACTS[1:4], "clv_method": "tracker.bet_clv@1"},
            {"by_sport[*].key": ["nba", "nfl"], "by_sport[*].bets": [2, 1]},
        ),
    ],
    "tracker.analytics": [
        (
            {"facts": FACTS},
            {
                "settled_count": 4,
                "longest_win_streak": 1,
                "current_streak.kind": "win",
                "clv.sample": 2,
            },
        ),
        (
            {"facts": []},
            {
                "settled_count": 0,
                "average_stake": None,
                "average_odds": None,
                "current_streak.kind": "none",
            },
        ),
        (
            {"facts": FACTS[:2]},
            {"longest_win_streak": 1, "longest_loss_streak": 1, "current_streak.kind": "loss"},
        ),
        ({"facts": FACTS[3:4]}, {"average_stake": 10.0, "clv.share_beating_close": 0.0}),
        ({"facts": FACTS[4:]}, {"settled_count": 0}),
    ],
    "calc.convert": [
        (
            {"request": {"odds": "+150", "odds_format": "american"}},
            {
                "price": {
                    "american": 150,
                    "decimal": 2.5,
                    "fractional": "3/2",
                    "implied_probability": 0.4,
                }
            },
        ),
        (
            {"request": {"odds": -110, "odds_format": "american"}},
            {
                "price": {
                    "american": -110,
                    "decimal": 1.9091,
                    "fractional": "10/11",
                    "implied_probability": 0.52381,
                }
            },
        ),
        (
            {"request": {"odds": "5/2", "odds_format": "fractional"}},
            {
                "price": {
                    "american": 250,
                    "decimal": 3.5,
                    "fractional": "5/2",
                    "implied_probability": 0.285714,
                }
            },
        ),
        (
            {"request": {"odds": 2.0, "odds_format": "decimal"}},
            {
                "price": {
                    "american": 100,
                    "decimal": 2.0,
                    "fractional": "1/1",
                    "implied_probability": 0.5,
                }
            },
        ),
        (
            {"request": {"odds": -100, "odds_format": "american"}},
            {
                "price": {
                    "american": 100,
                    "decimal": 2.0,
                    "fractional": "1/1",
                    "implied_probability": 0.5,
                }
            },
        ),
    ],
    "calc.no_vig": [
        (
            {"request": {"odds": [-110, -110], "odds_format": "american", "labels": None}},
            {"hold": 0.045455, "overround": 0.047619, "outcomes[*].no_vig_probability": [0.5, 0.5]},
        ),
        (
            {"request": {"odds": [2.0, 2.0], "odds_format": "decimal", "labels": ["A", "B"]}},
            {"hold": 0.0, "outcomes[*].label": ["A", "B"]},
        ),
        (
            {
                "request": {
                    "odds": [150, 240, 190],
                    "odds_format": "american",
                    "labels": ["Home", "Draw"],
                }
            },
            {"outcomes[*].label": ["Home", "Draw", "Outcome 3"]},
        ),
        (
            {"request": {"odds": ["1/1", "1/1"], "odds_format": "fractional", "labels": None}},
            {"overround": 0.0},
        ),
        (
            {"request": {"odds": [-200, 170], "odds_format": "american", "labels": None}},
            {"outcomes[*].implied_probability": [0.666667, 0.37037]},
        ),
    ],
    "calc.ev": [
        (
            {
                "request": {
                    "odds": "+150",
                    "odds_format": "american",
                    "win_probability": 0.45,
                    "stake": 25.0,
                }
            },
            {
                "ev_per_unit": 0.125,
                "expected_profit": 3.13,
                "breakeven_probability": 0.4,
                "edge": 0.05,
            },
        ),
        (
            {
                "request": {
                    "odds": 2.0,
                    "odds_format": "decimal",
                    "win_probability": 0.5,
                    "stake": 1.0,
                }
            },
            {"ev_per_unit": 0.0, "edge": 0.0},
        ),
        (
            {
                "request": {
                    "odds": -110,
                    "odds_format": "american",
                    "win_probability": 0.5,
                    "stake": 110.0,
                }
            },
            {"ev_per_unit": -0.045455},
        ),
        (
            {
                "request": {
                    "odds": "3/1",
                    "odds_format": "fractional",
                    "win_probability": 0.2,
                    "stake": 10.0,
                }
            },
            {"ev_per_unit": -0.2, "breakeven_probability": 0.25},
        ),
        (
            {
                "request": {
                    "odds": 300,
                    "odds_format": "american",
                    "win_probability": 0.3,
                    "stake": 1.0,
                }
            },
            {"ev_per_unit": 0.2, "win_probability": 0.3},
        ),
    ],
    "calc.parlay": [
        (
            {"request": {"legs": [_leg(-110, "e1", 0.55), _leg(150, "e2", 0.42)], "stake": 20.0}},
            {"combined_decimal": 4.7727, "payout": 95.45, "combined_probability": 0.231},
        ),
        (
            {"request": {"legs": [_leg(-110, "e1", 0.5), _leg(120, "e1", 0.4)], "stake": None}},
            {"combined_probability": None, "probability_status": "same_event_legs", "payout": None},
        ),
        (
            {"request": {"legs": [_leg(-110, None, None, "void")], "stake": 10.0}},
            {"combined_price": None, "active_legs": 0, "dropped_legs": 1, "payout": 10.0},
        ),
        (
            {"request": {"legs": [_leg(-110, None, 0.55), _leg(150, None, 0.42)], "stake": None}},
            {"probability_status": "unverified_legs"},
        ),
        (
            {
                "request": {
                    "legs": [_leg(200, None, 0.3), _leg(-200, None, None, "push")],
                    "stake": 5.0,
                }
            },
            {"combined_decimal": 3.0, "combined_probability": 0.3, "active_legs": 1},
        ),
    ],
    "calc.clv": [
        (
            {
                "request": {
                    "odds": 2.2,
                    "closing_odds": 2.0,
                    "closing_opposite_odds": None,
                    "odds_format": "decimal",
                }
            },
            {
                "clv": 0.1,
                "clv_percent": 10.0,
                "beat_close": True,
                "closing_no_vig_probability": None,
            },
        ),
        (
            {
                "request": {
                    "odds": -105,
                    "closing_odds": -120,
                    "closing_opposite_odds": 100,
                    "odds_format": "american",
                }
            },
            {"beat_close": True},
        ),
        (
            {
                "request": {
                    "odds": 2.0,
                    "closing_odds": 2.0,
                    "closing_opposite_odds": 2.0,
                    "odds_format": "decimal",
                }
            },
            {"clv": 0.0, "closing_no_vig_probability": 0.5, "no_vig_probability_delta": 0.0},
        ),
        (
            {
                "request": {
                    "odds": 1.8,
                    "closing_odds": 2.0,
                    "closing_opposite_odds": None,
                    "odds_format": "decimal",
                }
            },
            {"clv": -0.1, "beat_close": False},
        ),
        (
            {
                "request": {
                    "odds": "1/1",
                    "closing_odds": "4/5",
                    "closing_opposite_odds": "1/1",
                    "odds_format": "fractional",
                }
            },
            {"beat_close": True},
        ),
    ],
    # ------------------------------------------------------------------ F03
    "archive.placement_prices": [
        # Priced: the best at your books is summit +105 on away; cardinal is better overall.
        (
            {
                "legs": [
                    _placed_leg(
                        "moneyline",
                        "away",
                        None,
                        "2.000000",
                        [
                            ml("northline", -120, 100),
                            ml("cardinal", -110, 110),
                            ml("summit", -125, 105),
                        ],
                    )
                ],
                "book_ids": ["northline", "summit"],
                "sportsbooks": _KEYS,
            },
            {
                "statuses": ["priced"],
                "best_book_keys": ["summit"],
                "best_overall_book_keys": ["cardinal"],
                "reasons": [None],
            },
        ),
        # A price only at a book you do not hold: none_at_your_books, best overall shown.
        (
            {
                "legs": [
                    _placed_leg("moneyline", "home", None, "1.800000", [ml("cardinal", -110, 100)])
                ],
                "book_ids": ["northline"],
                "sportsbooks": _KEYS,
            },
            {
                "statuses": ["cannot_price"],
                "reasons": ["none_at_your_books"],
                "your_books_reasons": ["none_at_your_books"],
                "best_overall_book_keys": ["cardinal"],
                "best_prices": [None],
            },
        ),
        # No books known: books_unknown.
        (
            {
                "legs": [
                    _placed_leg("moneyline", "home", None, "1.800000", [ml("cardinal", -110, 100)])
                ],
                "book_ids": [],
                "sportsbooks": _KEYS,
            },
            {"reasons": ["books_unknown"], "your_books_reasons": ["books_unknown"]},
        ),
        # Every open quote 901 s old: stale_at_placement.
        (
            {
                "legs": [
                    _placed_leg(
                        "moneyline", "home", None, "1.800000", [ml("northline", -110, 100, at=OLD)]
                    )
                ],
                "book_ids": ["northline"],
                "sportsbooks": _KEYS,
            },
            {"reasons": ["stale_at_placement"], "best_overall_prices": [None]},
        ),
        # Only a suspended quote: no_usable_quote.
        (
            {
                "legs": [
                    _placed_leg(
                        "moneyline",
                        "home",
                        None,
                        "1.800000",
                        [ml("northline", -110, 100, status="suspended")],
                    )
                ],
                "book_ids": ["northline"],
                "sportsbooks": _KEYS,
            },
            {"reasons": ["no_usable_quote"]},
        ),
        # A coverage reason passes through, with no quotes.
        (
            {
                "legs": [
                    {
                        "market": "moneyline",
                        "outcome_key": "home",
                        "line": None,
                        "price": "1.800000",
                        "coverage_reason": "archive_gap",
                        "quotes": None,
                        "clock": None,
                    }
                ],
                "book_ids": ["northline"],
                "sportsbooks": _KEYS,
            },
            {"statuses": ["cannot_price"], "reasons": ["archive_gap"]},
        ),
        # A spread line only one book quotes: the other book's line is not compared.
        (
            {
                "legs": [
                    _placed_leg(
                        "spread",
                        "home",
                        -1.5,
                        "2.400000",
                        [spread("northline", -1.5, 140, -170), spread("summit", -2.5, 210, -260)],
                    )
                ],
                "book_ids": ["northline", "summit"],
                "sportsbooks": _KEYS,
            },
            {"best_book_keys": ["northline"], "best_lines": [-1.5], "lines": [-1.5]},
        ),
        # Provider ids that are not the keys: filtered by id, labelled by key.
        (
            {
                "legs": [
                    _placed_leg(
                        "moneyline",
                        "home",
                        None,
                        "1.800000",
                        [ml("sb_northline", -120, 100), ml("sb_summit", -125, 105)],
                    )
                ],
                "book_ids": ["sb_summit"],
                "sportsbooks": [["sb_northline", "northline"], ["sb_summit", "summit"]],
            },
            {"best_book_keys": ["summit"], "best_overall_book_keys": ["northline"]},
        ),
    ],
    "leak.week": [
        # The design note's worked example (B1): $50 at -125 (1.8); best at your books
        # northline -120 (1.833333): 50 x (1 - 1.8 / 1.833333) = 0.909... = $0.91. Close
        # best at your books summit -130 (1.769231): 1.8 / 1.769231 - 1 = 0.017391.
        (
            _week(
                [
                    _week_bet(
                        "b1",
                        "50.00",
                        "40.00",
                        "1.800000",
                        [
                            ml("northline", -120, 100),
                            ml("cardinal", -110, -105),
                            ml("summit", -125, 105),
                        ],
                        [ml("northline", -135, 115), ml("summit", -130, 110)],
                    )
                ]
            ),
            {
                "bet_overpaid": [0.91],
                "bet_clvs": [0.017391],
                "bet_best_book_keys": ["northline"],
                "bet_best_overall_book_keys": ["cardinal"],
                "bet_close_book_keys": ["summit"],
                "cost_overpaid": 0.91,
                "cost_share": 0.0182,
                "cost_interval_reason": "too_few_bets",
            },
        ),
        # A price at or above the best gives 0; a void bet gives no figure.
        (
            _week(
                [
                    _week_bet(
                        "b2", "10.00", "10.00", "2.100000", [ml("northline", 100, -120)], None
                    ),
                    {
                        **_week_bet("b3", "10.00", "0.00", "2.000000", None, None),
                        "result": "void",
                        "placement_reason": "void",
                        "close_reason": "void",
                    },
                ]
            ),
            {
                "bet_overpaid": [0.0, None],
                "cost_at_or_better": 1,
                "cost_reasons": ["void"],
                "clv_reasons": ["void"],
                "clv_pending_close": 1,
                "results_sample": 1,
            },
        ),
        # $1 at 1.83 against northline -120 (1.833333): 1 x (1 - 1.83 / 1.833333) = 0.0018,
        # $0.00 above the best price, but below it: not counted at or above the best.
        (
            _week([_week_bet("t1", "1.00", None, "1.830000", [ml("northline", -120, 100)], None)]),
            {"bet_overpaid": [0.0], "cost_priced": 1, "cost_at_or_better": 0},
        ),
        # $30,000 at exactly the best price, entered as American: -120 is recorded as
        # 1.833333 and -115 as 1.869565 (6 places, half up), each a little below the quote
        # (1.8333..., 1.869565217...). The best price is compared at the recorded
        # precision: $0.00 above it, both at or above it; each also at the best close: CLV
        # 0. A bet at 1.833332 is below -120: 30000 x (1 - 1.833332 / 1.833333) = 0.0164
        # -> $0.02, CLV 1.833332 / 1.833333 - 1 = -0.000001.
        (
            _week(
                [
                    _week_bet(
                        "x120",
                        "30000.00",
                        None,
                        "1.833333",
                        [ml("northline", -120, 100), ml("summit", -125, 105)],
                        [ml("northline", -120, 100)],
                    ),
                    _week_bet(
                        "x115",
                        "30000.00",
                        None,
                        "1.869565",
                        [ml("northline", -115, -105), ml("summit", -120, 100)],
                        [ml("summit", -115, -105)],
                    ),
                    _week_bet(
                        "xbelow",
                        "30000.00",
                        None,
                        "1.833332",
                        [ml("northline", -120, 100)],
                        [ml("northline", -120, 100)],
                    ),
                ]
            ),
            {
                "bet_overpaid": [0.0, 0.0, 0.02],
                "bet_best_book_keys": ["northline", "northline", "northline"],
                "cost_priced": 3,
                "cost_at_or_better": 2,
                "cost_overpaid": 0.02,
                "bet_clvs": [0.0, 0.0, -0.000001],
                "clv_beat_close": 0,
            },
        ),
        # Ten settled bets: ROI 15 / 100 = 0.15; residuals y - 1.5; s2 = 902.5 / 9;
        # se = sqrt(s2 / 10) / 10 = 0.316667; 0.15 -/+ 1.96 se = -0.470667, 0.770667.
        (
            _week(
                [
                    _week_result(f"r{i}", "10.00", profit)
                    for i, profit in enumerate(["10", "-10"] * 4 + ["10", "5"])
                ]
            ),
            {
                "results_roi": 0.15,
                "results_roi_low": -0.470667,
                "results_roi_high": 0.770667,
                "results_interval_reason": None,
            },
        ),
        # Nine settled bets: the rate, no bounds.
        (
            _week([_week_result(f"r{i}", "10.00", "10") for i in range(9)]),
            {
                "results_roi": 1.0,
                "results_roi_low": None,
                "results_interval_reason": "too_few_bets",
            },
        ),
        # Ten bets at the same rate: no interval, not a zero-width one.
        (
            _week([_week_result(f"r{i}", "10.00", "-10") for i in range(10)]),
            {
                "results_roi": -1.0,
                "results_roi_low": None,
                "results_interval_reason": "no_variation",
            },
        ),
        # An ROI interval that would go below -1 is clamped: R = 0, se = 1, low -1.96 -> -1.
        (
            _week(
                [_week_result(f"r{i}", "10.00", "-10") for i in range(9)]
                + [_week_result("r9", "10.00", "90")]
            ),
            {"results_roi": 0.0, "results_roi_low": -1.0, "results_roi_high": 1.96},
        ),
        # A share interval that would go below 0 is clamped: nine bets at the best price and
        # one at 1.5 against 1.909091 (2.14); share 2.14 / 100 = 0.0214, low 0.0.
        (
            _week(
                [
                    _week_bet(
                        f"s{i}", "10.00", None, "1.909091", [ml("northline", -110, -110)], None
                    )
                    for i in range(9)
                ]
                + [_week_bet("s9", "10.00", None, "1.500000", [ml("northline", -110, -110)], None)]
            ),
            {
                "cost_overpaid": 2.14,
                "cost_share": 0.0214,
                "cost_share_low": 0.0,
                "cost_share_high": 0.063344,
                "cost_interval_reason": None,
            },
        ),
        # 201 bets with max_bets 200: no cost or CLV, results as usual.
        (
            _week([_week_result(f"m{i}", "1.00", "1") for i in range(201)]),
            {
                "status": "too_many_bets",
                "cost_priced": None,
                "clv_sample": None,
                "bet_ids": [],
                "results_sample": 201,
                "results_profit": 201.0,
            },
        ),
        # A parlay counts in the results only.
        (
            _week(
                [
                    {
                        **_week_result("p1", "10.00", "-10"),
                        "bet_type": "parlay",
                        "placement_reason": "not_a_single",
                        "close_reason": "not_a_single",
                    }
                ]
            ),
            {
                "type_keys": ["parlay"],
                "cost_reasons": ["not_a_single"],
                "cost_priced": 0,
                "results_sample": 1,
            },
        ),
        # Provider ids that differ from the keys: filtered by id, labelled by key.
        (
            {
                **_week(
                    [
                        _week_bet(
                            "k1",
                            "10.00",
                            None,
                            "1.800000",
                            [ml("sb_northline", -120, 100), ml("sb_summit", -125, 105)],
                            None,
                        )
                    ]
                ),
                "book_ids": ["sb_summit"],
                "sportsbooks": [["sb_northline", "northline"], ["sb_summit", "summit"]],
            },
            {"bet_best_book_keys": ["summit"], "bet_best_overall_book_keys": ["northline"]},
        ),
    ],
}


# ------------------------------------------------------------------ F01 Check My Bet
def _sp(book: str, home: int, away: int, line: float = -3.5, at: str | None = FRESH) -> list[Any]:
    return [book, "open", at, [["home", line, home], ["away", -line, away]]]


#: The design note's worked example: four books quote home -3.5. Each book's home no-vig
#: probability is 0.495670, 0.5, 0.489166 and 0.504330; the mean is 0.497291, the price
#: 1 / 0.497291 = 2.0109 (+101), and the cost of -110 is 100 x (1 - 1.909091 x 0.497291)
#: = 5.06. Kestrel's -105 is the best price; northline's -108 the best at your books.
CHECK_SPREAD = [
    _sp("northline", -108, -112),
    _sp("cardinal", -110, -110),
    _sp("kestrel", -105, -115),
    _sp("summit", -112, -108),
]
#: Three books at -110/-110: every no-vig probability is 0.5.
CHECK_EVEN = [ml("a", -110, -110), ml("b", -110, -110), ml("c", -110, -110)]


def _check(quotes: list[Any], **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "quotes": quotes,
        "clock": UP,
        "books": [],
        "market": "moneyline",
        "outcome_key": "home",
        "line": None,
        "offered": -110,
    }
    args.update(kw)
    return args


def _slip_leg(event_id: str, quotes: list[Any], offered: int | None, **kw: Any) -> dict[str, Any]:
    return {"event_id": event_id, "games": [event_id], **_check(quotes, offered=offered, **kw)}


CURATED["check.leg"] = [
    (
        _check(
            CHECK_SPREAD,
            books=["northline", "cardinal"],
            market="spread",
            line=-3.5,
        ),
        {
            "status": "priced",
            "fair_probability": 0.497291,
            "fair_price": {
                "american": 101,
                "decimal": 2.0109,
                "fractional": "93/92",
                "implied_probability": 0.497291,
            },
            "books_used": 4,
            "best_book_key": "kestrel",
            "your_best_book_key": "northline",
            "cost_per_100": 5.06,
            "stale_after_seconds": 900,
        },
    ),
    # Only two books quote the line.
    (
        _check(CHECK_SPREAD[:2], market="spread", line=-3.5),
        {"status": "cannot_price", "reason": "too_few_books", "fair_probability": None},
    ),
    # Every quote on the line is 901 s old.
    (
        _check([_sp(b, -110, -110, at=OLD) for b in ("a", "b", "c")], market="spread", line=-3.5),
        {"status": "cannot_price", "reason": "stale_quotes"},
    ),
    # The books quote -3.5; the slip says -4.5.
    (
        _check(CHECK_SPREAD, market="spread", line=-4.5),
        {"status": "cannot_price", "reason": "line_not_offered"},
    ),
    (
        _check([]),
        {"status": "cannot_price", "reason": "no_usable_quote"},
    ),
    # No books known, no offered price: priced, but neither best at your books nor a cost.
    (
        _check(CHECK_EVEN, offered=None),
        {
            "status": "priced",
            "fair_probability": 0.5,
            "your_books_reason": "books_unknown",
            "cost_per_100": None,
            "cost_reason": "no_offered_price",
        },
    ),
    # +110 against a fair 0.5: 100 x (1 - 2.1 x 0.5) = -5.00, better than the consensus.
    (
        _check(CHECK_EVEN, offered=110, books=["z"]),
        {"cost_per_100": -5.0, "your_books_reason": "none_at_your_books"},
    ),
    # Two books quote two outcomes, one three: not one market.
    (
        _check(
            [
                *CHECK_EVEN[:2],
                [
                    "c",
                    "open",
                    FRESH,
                    [["home", None, 150], ["draw", None, 240], ["away", None, 190]],
                ],
            ]
        ),
        {"status": "cannot_price", "reason": "inconsistent_market"},
    ),
    # A three-way market, the draw: implied 0.4, 0.294118 and 0.344828 at each book, so the
    # draw's no-vig probability is 0.294118 / 1.038945 = 0.283093.
    (
        _check(
            [
                [b, "open", FRESH, [["home", None, 150], ["draw", None, 240], ["away", None, 190]]]
                for b in ("a", "b", "c")
            ],
            outcome_key="draw",
            offered=240,
        ),
        {"status": "priced", "fair_probability": 0.283093, "books_used": 3},
    ),
]

CURATED["check.unpriced_leg"] = [
    (
        {"offered": -110, "outcome_key": "home", "line": -3.5},
        {
            "status": "cannot_price",
            "reason": None,
            "offered": {
                "american": -110,
                "decimal": 1.9091,
                "fractional": "10/11",
                "implied_probability": 0.52381,
            },
            "fair_probability": None,
        },
    ),
    ({"offered": None, "outcome_key": None, "line": None}, {"offered": None, "line": None}),
    ({"offered": 100, "outcome_key": "over", "line": 221.5}, {"line": 221.5}),
    ({"offered": 135, "outcome_key": None, "line": None}, {"cost_per_100": None}),
    ({"offered": -250, "outcome_key": "draw", "line": None}, {"outcome_key": "draw"}),
]

_NOW_CLOCK = {"now": NOW}
CURATED["check.slip"] = [
    # One leg: nothing to combine.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {
            "status": None,
            "fair_probability": None,
            "legs_counted": None,
            "min_books_used": None,
            "as_of": None,
        },
    ),
    # 0.5 x 0.5 = 0.25 (+300); offered 1.909091 x 1.909091 = 3.644628, cost
    # 100 x (1 - 3.644628 x 0.25) = 8.88. Each leg is the mean of 3 books, as of the clock.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110), _slip_leg("e2", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {
            "status": "priced",
            "fair_probability": 0.25,
            "legs_counted": 2,
            "min_books_used": 3,
            "as_of": NOW,
            "cost_per_100": 8.88,
            "offered_source": "product_of_legs",
        },
    ),
    # A leg of 4 books (the worked example) and a leg of 3: the sample size is the fewer.
    (
        {
            "legs": [
                _slip_leg("e1", CHECK_SPREAD, -110, market="spread", line=-3.5),
                _slip_leg("e2", CHECK_EVEN, -110),
            ],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {"status": "priced", "legs_counted": 2, "min_books_used": 3, "as_of": NOW},
    ),
    # Priced from the archive: the legs' quotes were captured at 19:12 and 19:06, so the
    # combined price is as of 19:06, the older capture, not the clock (19:30).
    (
        {
            "legs": [
                {
                    **_slip_leg("e1", CHECK_SPREAD, -110, market="spread", line=-3.5),
                    "captured_at": "2026-03-14T19:12:00Z",
                },
                {**_slip_leg("e2", CHECK_EVEN, -110), "captured_at": "2026-03-14T19:06:00Z"},
            ],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {"status": "priced", "min_books_used": 3, "as_of": "2026-03-14T19:06:00Z"},
    ),
    # A leg with a capture time beside one without: the capture time is the older.
    (
        {
            "legs": [
                {**_slip_leg("e1", CHECK_EVEN, -110), "captured_at": "2026-03-14T19:12:00Z"},
                _slip_leg("e2", CHECK_EVEN, -110),
            ],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {"as_of": "2026-03-14T19:12:00Z"},
    ),
    # The slip's own total +260: 100 x (1 - 3.6 x 0.25) = 10.00.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110), _slip_leg("e2", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": 260,
            "offered_rule": "slip_total",
        },
        {"cost_per_100": 10.0, "offered_source": "slip_total"},
    ),
    # Two legs in one game.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110), _slip_leg("e1", CHECK_EVEN, 120)],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {"status": "cannot_price", "reason": "same_game", "fair_probability": None},
    ),
    # A prop of a player whose only possible game is e1, beside a leg in e1.
    (
        {
            "legs": [
                _slip_leg("e1", CHECK_EVEN, -110),
                {"event_id": None, "games": ["e1"], "offered": 100},
            ],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {"status": "cannot_price", "reason": "same_game"},
    ),
    # A leg that could not be priced.
    (
        {
            "legs": [
                _slip_leg("e1", CHECK_EVEN, -110),
                {"event_id": None, "games": [], "offered": 100},
            ],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
        },
        {
            "status": "cannot_price",
            "reason": "leg_cannot_price",
            "min_books_used": None,
            "as_of": None,
        },
    ),
    # Two different totals on the slip.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110), _slip_leg("e2", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "unclear",
        },
        {"status": "priced", "offered": None, "cost_reason": "offered_unclear"},
    ),
    # A header states 3 legs and 2 were read: no combined number at all.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110), _slip_leg("e2", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": 600,
            "offered_rule": "slip_total",
            "stated_legs": 3,
            "parlay_stated": True,
        },
        {
            "status": "cannot_price",
            "reason": "legs_differ",
            "legs_counted": 2,
            "fair_probability": None,
            "offered": None,
            "cost_per_100": None,
        },
    ),
    # A parlay total with one leg read.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": 170,
            "offered_rule": "slip_total",
            "stated_legs": None,
            "parlay_stated": True,
        },
        {"status": "cannot_price", "reason": "legs_differ", "legs_counted": 1},
    ),
    # The stated count matches the legs read: priced as usual.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110), _slip_leg("e2", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
            "stated_legs": 2,
            "parlay_stated": True,
        },
        {"status": "priced", "fair_probability": 0.25, "cost_per_100": 8.88},
    ),
    # A single leg on a slip that says it is a single: nothing to combine.
    (
        {
            "legs": [_slip_leg("e1", CHECK_EVEN, -110)],
            "clock": _NOW_CLOCK,
            "offered_total": None,
            "offered_rule": "product_of_legs",
            "stated_legs": 1,
            "parlay_stated": False,
        },
        {"status": None, "legs_counted": None},
    ),
]

# ------------------------------------------------------------- records (F05)
_NY = {"tax_year": 2026, "time_zone": "America/New_York"}
_END = {"now": "2027-01-02T12:00:00Z"}
_RULE = [
    {
        "first_tax_year": 2026,
        "last_tax_year": None,
        "loss_fraction": "0.90",
        "checked_on": "2026-12-03",
        "citation": "26 U.S.C. 165(d), as amended by Public Law 119-21 (2025), section 70114",
    }
]


def _wager(profit: str | None, when: str, key: str = "book a", name: str = "Book A") -> list[Any]:
    return [key, name, profit, when, "settled"]


def _two(winnings: str, losses: str) -> list[list[Any]]:
    return [
        _wager(winnings, "2026-05-01T18:00:00Z"),
        _wager(f"-{losses}", "2026-06-01T18:00:00Z"),
    ]


CURATED["records.tax_year"] = [
    # An empty year: zeros as "0.00", no sportsbook, through 31 December.
    (
        {"wagers": [], "statements": [], "period": _NY, "clock": _END},
        {
            "totals.wagers": 0,
            "totals.winnings": "0.00",
            "totals.net": "0.00",
            "through": "2026-12-31",
            "by_sportsbook[*].sportsbook": [],
            "missing_periods[*].start": [],
        },
    ),
    # The year boundaries in New York: 03:00 UTC on 1 January 2026 is 2025; 04:30 UTC on 1
    # January 2027 is 31 December 2026; 05:30 UTC on 1 January 2026 is 1 January 2026.
    (
        {
            "wagers": [
                _wager("-50.00", "2026-01-01T03:00:00Z"),
                _wager("100.00", "2026-01-01T05:30:00Z"),
                _wager("77.77", "2027-01-01T04:30:00Z"),
            ],
            "statements": [],
            "period": _NY,
            "clock": _END,
        },
        {
            "totals.wagers": 2,
            "totals.winnings": "177.77",
            "totals.losses": "0.00",
            "days[*].date": ["2026-01-01", "2026-12-31"],
            "missing_periods[*].days": [365],
            "missing_periods[*].wagers": [2],
            "counted[*].line": [1, 2],
        },
    ),
    # Ten profits of 0.10 and 0.20 on one day: exactly 1.50 (a float sum is not).
    (
        {
            "wagers": [
                _wager("0.10" if n % 2 == 0 else "0.20", f"2026-07-04T16:0{n}:00Z")
                for n in range(10)
            ],
            "statements": [],
            "period": _NY,
            "clock": _END,
        },
        {"days[*].winnings": ["1.50"], "days[*].wagers": [10], "totals.net": "1.50"},
    ),
    # A statement for January to March, today 15 June: the gap runs 1 April to 15 June;
    # a stake and payout row is payout - stake; the covered day matches.
    (
        {
            "wagers": [
                _wager("9.09", "2026-02-10T18:00:00Z"),
                _wager("-5.00", "2026-05-10T18:00:00Z"),
            ],
            "statements": [
                [
                    "st_1",
                    "2026-01-01",
                    "2026-03-31",
                    [["Book A", "book a"]],
                    [[0, "2026-02-10", None, "10.00", "19.09"]],
                ]
            ],
            "period": _NY,
            "clock": {"now": "2026-06-15T16:00:00Z"},
        },
        {
            "through": "2026-06-15",
            "missing_periods[*].start": ["2026-04-01"],
            "missing_periods[*].end": ["2026-06-15"],
            "missing_periods[*].days": [76],
            "missing_periods[*].wagers": [1],
            "by_sportsbook[*].covered_days": [90],
            "by_sportsbook[*].status": ["match"],
            "days[*].status": ["match", "not_covered"],
        },
    ),
    # A statement with one net line per day: the net matches, the split does not.
    (
        {
            "wagers": [
                _wager("45.45", "2026-01-03T23:00:00Z"),
                _wager("-20.00", "2026-01-04T00:00:00Z"),
            ],
            "statements": [
                [
                    "st_1",
                    "2026-01-01",
                    "2026-01-31",
                    [["Book A", "book a"]],
                    [[0, "2026-01-03", "25.45", None, None]],
                ]
            ],
            "period": _NY,
            "clock": _END,
        },
        {
            "days[*].status": ["net_matches"],
            "by_sportsbook[*].status": ["net_matches"],
            "by_sportsbook[*].difference_winnings": ["-20.00"],
            "by_sportsbook[*].difference_net": ["0.00"],
        },
    ),
    # A book that dates in UTC: 23:30 New York on 3 January is 4 January on the
    # statement. Both days differ; the covered totals match.
    (
        {
            "wagers": [_wager("10.00", "2026-01-04T04:30:00Z")],
            "statements": [
                [
                    "st_1",
                    "2026-01-01",
                    "2026-01-31",
                    [["BOOK A", "book a"]],
                    [[0, "2026-01-04", "10.00", None, None]],
                ]
            ],
            "period": _NY,
            "clock": _END,
        },
        {
            "days[*].date": ["2026-01-03", "2026-01-04"],
            "days[*].status": ["differs", "differs"],
            "by_sportsbook[*].status": ["total_matches"],
            "by_sportsbook[*].sportsbook": ["BOOK A"],
        },
    ),
    # A statement line dated after today in New York (the statement ends on today's UTC
    # date): it counts and its day is covered; the gap stops at today.
    (
        {
            "wagers": [_wager("4.00", "2026-12-03T01:00:00Z")],
            "statements": [
                [
                    "st_1",
                    "2026-01-01",
                    "2026-12-03",
                    [["Book A", "book a"]],
                    [[0, "2026-12-03", "6.00", None, None]],
                ]
            ],
            "period": _NY,
            "clock": {"now": "2026-12-03T02:00:00Z"},
        },
        {
            "through": "2026-12-02",
            "days[*].date": ["2026-12-02", "2026-12-03"],
            "days[*].covered": [True, True],
            "by_sportsbook[*].statement_winnings": ["6.00"],
            "missing_periods[*].start": [],
        },
    ),
    # Honolulu: 09:59 UTC on 1 January 2027 is still 31 December 2026; a bet without an
    # amount is counted apart.
    (
        {
            "wagers": [
                _wager("1.00", "2027-01-01T09:59:00Z"),
                _wager(None, "2026-03-01T00:00:00Z"),
            ],
            "statements": [],
            "period": {"tax_year": 2026, "time_zone": "Pacific/Honolulu"},
            "clock": _END,
        },
        {"totals.wagers": 1, "totals.wagers_without_amount": 1, "days[*].date": ["2026-12-31"]},
    ),
]

CURATED["records.loss_estimate"] = [
    (
        {"wagers": _two("10000.00", "8000.00"), "period": _NY, "rules": _RULE},
        {"loss_cap": "7200.00", "deductible_estimate": "7200.00", "limited_by": "losses"},
    ),
    (
        {"wagers": _two("5000.00", "12000.00"), "period": _NY, "rules": _RULE},
        {"loss_cap": "10800.00", "deductible_estimate": "5000.00", "limited_by": "winnings"},
    ),
    (
        {"wagers": _two("1234.56", "1000.05"), "period": _NY, "rules": _RULE},
        {"loss_cap": "900.05", "deductible_estimate": "900.05", "limited_by": "losses"},
    ),
    (
        {"wagers": [_wager("50.00", "2026-05-01T18:00:00Z")], "period": _NY, "rules": _RULE},
        {"loss_cap": "0.00", "deductible_estimate": "0.00", "limited_by": "losses"},
    ),
    (
        {
            "wagers": [_wager("-10.00", "2025-05-01T18:00:00Z")],
            "period": {"tax_year": 2025, "time_zone": "America/New_York"},
            "rules": _RULE,
        },
        {"status": "no_rule_for_year", "loss_cap": None, "losses": "10.00", "wagers": 1},
    ),
]
