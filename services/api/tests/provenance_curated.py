"""Curated test vectors of the P0.2 methods: hand-built inputs for the edge cases, each with
the outputs worked out by hand that matter for it (``expect``, a subset of the outputs).

``scripts/pin_method_vectors.py --vectors`` checks every ``expect`` against the method, then
writes the full outputs to ``tests/provenance_data/vectors/<id>@<version>.json``. The vector
test then requires every later run to give those outputs exactly.
"""

from __future__ import annotations

from typing import Any

from .trend_support import EXPECTED as TREND_EXPECTED
from .trend_support import pattern_rows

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

#: The trend stress test (F10): four offers on 24.5, so the consensus line is 24.5.
TREND_OFFERS = [offer(book, 24.5, -110, -110) for book in ("a", "b", "c", "d")]
PATTERN_ROWS = pattern_rows()
PATTERN_NO_MARKERS = pattern_rows(markers=False)


def trend(record: str, *, older: str = "", overtime: str = "") -> list[list[Any]]:
    """A ``trend_log`` from text, newest first: ``O`` 30 (over 24.5), ``U`` 10, ``P`` 24.5
    (a push); ``older`` follows the window's games; ``overtime`` marks each game ``*`` past
    regulation, ``-`` not (the default), ``?`` not reported."""
    values = {"O": 30.0, "U": 10.0, "P": 24.5}
    games = record + older
    marks = overtime.ljust(len(games), "-")
    return [
        [f"e{i}", i % 2 == 0, "t_a", values[c], {"*": True, "-": False, "?": None}[marks[i]]]
        for i, c in enumerate(games)
    ]


def _trend_case(
    log: list[list[Any]], window: str, *, split: str = "all", opponent: str | None = None
) -> dict[str, Any]:
    return {
        "offers": TREND_OFFERS,
        "clock": UP,
        "trend_log": log,
        "window": window,
        "split": split,
        "opponent": opponent,
    }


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


# ------------------------------------------------------------ Dollar View (F06)
def dv(
    won: float | None,
    fair_won: float | None = None,
    cost: float | None = None,
    p: float | None = None,
    books: int | None = None,
    basis: str | None = None,
    as_of: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """One restatement per $100, written out by hand."""
    return {
        "risked": 100.0,
        "won": won,
        "fair_won": fair_won,
        "cost": cost,
        "fair_probability": p,
        "fair_books": books,
        "fair_basis": basis,
        "fair_as_of": as_of,
        "cannot_price": reason,
    }


def vs(won: float, fair_won: float, cost: float, p: float, books: int = 2) -> dict[str, Any]:
    """Priced against a consensus of ``books`` sportsbooks at ``NOW``."""
    return dv(won, fair_won, cost, p, books, "consensus", NOW)


def unpriced(won: float | None, reason: str, books: int = 2) -> dict[str, Any]:
    """Against a consensus that cannot price this quote."""
    return dv(won, books=books, basis="consensus", as_of=NOW, reason=reason)


#: The design note's example 1: Northline -120/+100 and Cardinal -110/-110 make a consensus
#: of 0.51087/0.48913 from 2 books; Summit (-105/-115) is stale and is not compared.
DOLLAR_ODDS = [
    ml("northline", -120, 100),
    ml("cardinal", -110, -110),
    ml("summit", -105, -115, at=OLD),
]
#: Example 2: +105 against a consensus of 0.5 from two other books.
DOLLAR_VALUE = [ml("a", -125, 105), ml("b", -110, -110), ml("c", -110, -110)]
UPCOMING = {"status": "upcoming", "score": None}


def _calc(odds: Any, fmt: str = "american") -> dict[str, Any]:
    return {"request": {"odds": odds, "odds_format": fmt}}


# ------------------------------------------------- F09: value.consensus_stress
def aged(book: str, home: int, away: int, seconds: int) -> list[Any]:
    """A moneyline quote made ``seconds`` before ``NOW``."""
    minutes, rest = divmod(30 * 60 - seconds, 60)
    stamp = f"2026-03-14T19:{minutes:02d}:{rest:02d}Z" if minutes >= 0 else ""
    assert stamp, seconds
    return ml(book, home, away, at=stamp)


#: The F09 fixtures (docs/features/f09.md): northline +150 is 60 s old and the best home
#: price; the other books are 120, 180, 240 and 300 s old; oldmill is 1,200 s old (stale).
_NL = aged("northline", 150, -190, 60)
_STALE = aged("oldmill", 160, -200, 1200)
F09_DRIVER = [
    _NL,
    aged("cardinal", 145, -185, 120),
    aged("summit", 140, -180, 180),
    aged("kestrel", 142, -182, 240),
    aged("blueharbor", 100, -120, 300),
    _STALE,
]
F09_OUTLIER = [
    _NL,
    aged("cardinal", 115, -135, 120),
    aged("summit", 118, -140, 180),
    aged("kestrel", 112, -132, 240),
    aged("blueharbor", 120, -142, 300),
    _STALE,
]
F09_ROBUST = [
    _NL,
    aged("cardinal", 146, -182, 120),
    aged("summit", 118, -140, 180),
    aged("kestrel", 112, -132, 240),
    aged("blueharbor", 120, -142, 300),
    _STALE,
]
F09_THIN = [q for q in F09_ROBUST if q[0] != "blueharbor"]
F09_TWO = [_NL, aged("cardinal", 115, -135, 120), aged("summit", 118, -140, 180), _STALE]


def _home(quotes: list[Any], clock: dict[str, Any] = UP) -> dict[str, Any]:
    return {
        "quotes": quotes,
        "clock": clock,
        "market": "moneyline",
        "line": None,
        "keys": "home|away",
        "outcome": "home",
    }


def _near_zero(cardinal: int) -> list[Any]:
    """Without northline, cardinal's +128 or +129 against summit, kestrel and blueharbor
    (consensus 0.437977) leaves an edge just below or just above 0."""
    return [
        aged("northline", 150, -190, 60),
        aged("cardinal", cardinal, -180, 120),
        aged("summit", 120, -140, 180),
        aged("kestrel", 118, -138, 240),
        aged("blueharbor", 122, -142, 300),
    ]


# ------------------------------------------------------- open scorecards (F12)
def _ml3(book: str, home: int, draw: int, away: int) -> list[Any]:
    return [book, "open", FRESH, [["home", None, home], ["draw", None, draw], ["away", None, away]]]


def _total(book: str, line: float, over: int, under: int) -> list[Any]:
    return [book, "open", FRESH, [["over", line, over], ["under", line, under]]]


def _flag(
    market: str,
    keys: str,
    outcome: str,
    group_line: float | None,
    flagged: list[Any],
    closing: list[Any] | None,
    final: tuple[int, int] | None,
) -> dict[str, Any]:
    """A ``flag`` input of ``scorecard.value_flag``: quotes 60 s old at the flag and at
    the close (the clock of both is ``UP``)."""
    return {
        "market": market,
        "keys": keys,
        "outcome": outcome,
        "group_line": group_line,
        "flagged": {"captured_at": NOW, "quotes": flagged, "clock": UP},
        "closing": None
        if closing is None
        else {"captured_at": NOW, "quotes": closing, "clock": UP},
        "final": None if final is None else {"home": final[0], "away": final[1]},
    }


_CRITIC = [
    spread("northline", -3.5, -110, -110),
    spread("cardinal", -3.5, -110, -110),
    spread("blueharbor", -3.5, -125, 105),
]
_HOME_SPREAD = [
    spread("northline", -3.5, -110, -110),
    spread("cardinal", -3.5, -110, -110),
    spread("summit", -3.5, 105, -125),
]
_OVER_220 = [
    _total("northline", 220.0, -110, -110),
    _total("cardinal", 220.0, -110, -110),
    _total("kestrel", 220.0, 110, -130),
]
_TOTAL_221 = [_total("northline", 221.0, -110, -110), _total("cardinal", 221.0, -110, -110)]
_UNDER = [
    _total("northline", 220.5, -110, -110),
    _total("cardinal", 220.5, -110, -110),
    _total("kestrel", 220.5, -130, 110),
]
_ONE_BOOK_TOTAL = [_total("northline", 220.5, -110, -110), _total("cardinal", 221.5, -110, -110)]
_ML_FLAG = [ml("northline", -110, -110), ml("cardinal", -110, -110), ml("summit", 105, -125)]
_THREE = [
    _ml3("northline", 150, 220, 180),
    _ml3("cardinal", 150, 220, 180),
    _ml3("oldmill", 150, 260, 180),
]
_THREE_HOME = [
    _ml3("northline", 150, 220, 180),
    _ml3("cardinal", 150, 220, 180),
    _ml3("kestrel", 170, 220, 180),
]
_EDGE_ZERO = [ml("northline", 101, -260), ml("cardinal", 126, -110), ml("summit", 131, -200)]

_SUMMARY_ARGS = {"min_sample": 30, "min_games": 30, "z": 1.96}
#: CLV of the 30 games of the summary cases: +0.02 for 18, -0.01 for 12.
_CLV_30 = [0.02] * 18 + [-0.01] * 12


def _facts_one_per_game() -> list[list[Any]]:
    return [
        [i + 1, i + 1, 0.5, 0.01, _CLV_30[i], "won" if i < 16 else "lost", None] for i in range(30)
    ]


def _facts_doubled() -> list[list[Any]]:
    return [
        [2 * i + k + 1, i + 1, 0.5, 0.01, _CLV_30[i], "won" if i < 16 else "lost", None]
        for i in range(30)
        for k in range(2)
    ]


def _facts_in_games(records: int, games: int, reasons: bool = False) -> list[list[Any]]:
    """``records`` records spread over ``games`` games in turn; with ``reasons`` none has a
    close or a result, and the three closing reasons take turns."""
    names = ("no_closing_capture", "line_not_quoted_at_close", "too_few_books_at_close")
    out = []
    for i in range(records):
        if reasons:
            out.append([i + 1, i % games + 1, 0.3, 0.02, None, None, names[i % 3]])
        else:
            out.append([i + 1, i % games + 1, 0.3, 0.02, 0.01, "won", None])
    return out


# ------------------------------------------------------ tracker.tag_results (F15)
def _tag_line(
    index: int,
    result: str,
    profit: str | None,
    clv: float | None = None,
    stake: str = "10.00",
    tags: tuple[int, ...] = (0,),
) -> list[Any]:
    return [f"bet{index:04d}", result, stake, profit, clv, list(tags)]


#: (a) 30 bets of 10.00: 15 won at 2.000000 (profit 10.00), 15 lost. R = 0,
#: sum(e^2) = 3000, S = 300, var = 30/29 * 3000/90000 = 0.0344828, se = 0.185695,
#: interval -0.363963 to 0.363963.
TAG_A = [_tag_line(i, "won", "10.00") for i in range(15)] + [
    _tag_line(i, "lost", "-10.00") for i in range(15, 30)
]
A_EXPECT: dict[str, Any] = {
    "min_settled_bets": 30,
    "tags[*].settled": [30],
    "tags[*].counted": [30],
    "tags[*].unpriced": [0],
    "tags[*].status": ["ok"],
    "tags[*].staked": [300.0],
    "tags[*].profit": [0.0],
    "tags[*].roi": [0.0],
    "tags[*].interval_status": ["ok"],
    "tags[*].roi_low": [-0.363963],
    "tags[*].roi_high": [0.363963],
}
#: (e) 29 lost and 1 won at 1.500000: P = -285, R = -0.95, e = -0.5 (29 times) and 14.5,
#: sum(e^2) = 217.5, var = 30/29 * 217.5/90000 = 0.0025, se = 0.05: R - 1.96 se = -1.048,
#: floored to -1.0; R + 1.96 se = -0.852.
TAG_E = [_tag_line(i, "lost", "-10.00") for i in range(29)] + [_tag_line(29, "won", "5.00")]
#: (d) 15 lines with CLV 0.052632 and 15 with 0.0: mean 0.026316.
TAG_D = [_tag_line(i, "won", "10.00", 0.052632) for i in range(15)] + [
    _tag_line(i, "lost", "-10.00", 0.0) for i in range(15, 30)
]
#: The "Own model" tag of the results fixture: (a) with the CLVs of (d) and one void bet
#: with CLV 0.0: counted 30, CLV sample 31, mean 15 x 0.052632 / 31 = 0.025467.
TAG_OWN = [*TAG_D, _tag_line(30, "void", "0.00", 0.0)]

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
    "value.consensus_stress": [
        # blueharbor's no-vig home probability is 0.5 / (0.5 + 0.545455) = 0.478261; without
        # it the consensus is (0.386048 + 0.393258 + 0.390344) / 3 = 0.389883 and the edge
        # 0.389883 x 2.5 - 1 = -0.025291: the one removal that erases. oldmill is stale.
        (
            _home(F09_DRIVER),
            {
                "best_book_key": "northline",
                "book_keys": ["northline", "cardinal", "summit", "kestrel", "blueharbor"],
                "roles": ["best", "consensus", "consensus", "consensus", "consensus"],
                "age_seconds": [60, 120, 180, 240, 300],
                "erases": [False, False, False, False, True],
                "consensus_without": [0.420621, 0.420621, 0.418218, 0.419189, 0.389883],
                "edge_without": [0.030522, 0.051553, 0.045544, 0.047973, -0.025291],
                "best_without_keys": [
                    "cardinal",
                    "northline",
                    "northline",
                    "northline",
                    "northline",
                ],
                "fragile": True,
                "thin_coverage": False,
                "one_book_erases": True,
            },
        ),
        # Without northline the best is blueharbor +120 = 2.20 against (0.447406 + 0.440205 +
        # 0.453267) / 3 = 0.446959: 0.446959 x 2.2 - 1 = -0.016689. The best book erases.
        (
            _home(F09_OUTLIER),
            {
                "erases": [True, False, False, False, False],
                "best_without_keys": [
                    "blueharbor",
                    "northline",
                    "northline",
                    "northline",
                    "northline",
                ],
                "consensus_without": [0.446959, 0.443327, 0.445727, 0.441373, 0.446959],
                "edge_without": [-0.016689, 0.108317, 0.114317, 0.103433, 0.117398],
                "fragile": True,
                "thin_coverage": False,
            },
        ),
        # cardinal +146/-182: 1/2.46 = 0.406504, 1/1.549451 = 0.645390, no-vig 0.386450.
        (
            _home(F09_ROBUST),
            {
                "no_vig_probabilities": [0.379085, 0.38645, 0.440205, 0.453267, 0.436508],
                "erases": [False, False, False, False, False],
                "edge_without": [0.090584, 0.108317, 0.06352, 0.052636, 0.066601],
                "fragile": False,
                "one_book_erases": False,
            },
        ),
        (
            _home(F09_THIN),
            {
                "coverage_min_books": 4,
                "thin_coverage": True,
                "one_book_erases": False,
                "fragile": True,
            },
        ),
        (
            _home(F09_TWO),
            {
                "best_without_keys": [None, None, None],
                "consensus_without": [None, None, None],
                "edge_without": [None, None, None],
                "erases": [True, True, True],
                "thin_coverage": True,
                "fragile": True,
            },
        ),
        # Three-way: a's draw +260 is the best; without a, b's +230 against c and d is below 0.
        (
            {
                "quotes": [
                    [
                        "a",
                        "open",
                        "2026-03-14T19:29:00Z",
                        [["home", None, 150], ["away", None, 180], ["draw", None, 260]],
                    ],
                    [
                        "b",
                        "open",
                        "2026-03-14T19:28:00Z",
                        [["home", None, 155], ["away", None, 175], ["draw", None, 230]],
                    ],
                    [
                        "c",
                        "open",
                        "2026-03-14T19:27:00Z",
                        [["home", None, 145], ["away", None, 185], ["draw", None, 220]],
                    ],
                    [
                        "d",
                        "open",
                        "2026-03-14T19:26:00Z",
                        [["home", None, 150], ["away", None, 170], ["draw", None, 225]],
                    ],
                ],
                "clock": UP,
                "market": "moneyline",
                "line": None,
                "keys": "home|away|draw",
                "outcome": "draw",
            },
            {
                "book_keys": ["a", "b", "c", "d"],
                "best_without_keys": ["b", "a", "a", "a"],
                "erases": [True, False, False, False],
                "thin_coverage": True,
            },
        ),
        # A group on a line that is not the consensus line (4.5; 3.5 has more books): only
        # the four books at 4.5 take part. Without kestrel the edge is just above 0, without
        # cardinal just below.
        (
            {
                "quotes": [
                    spread("northline", 4.5, -105, -115, at="2026-03-14T19:29:00Z"),
                    spread("cardinal", 4.5, -115, -105, at="2026-03-14T19:28:00Z"),
                    spread("summit", 4.5, -118, -102, at="2026-03-14T19:27:00Z"),
                    spread("kestrel", 4.5, -112, -108, at="2026-03-14T19:26:40Z"),
                    spread("blueharbor", 3.5, -108, -112),
                    spread("oldmill", 3.5, -110, -110),
                    spread("x", 3.5, -110, -110),
                    spread("y", 3.5, -110, -110),
                    spread("z", 3.5, -110, -110),
                ],
                "clock": UP,
                "market": "spread",
                "line": 4.5,
                "keys": "home|away",
                "outcome": "home",
            },
            {
                "book_keys": ["northline", "cardinal", "summit", "kestrel"],
                "age_seconds": [60, 120, 180, 200],
                "edge_without": [-0.026884, -0.002632, -0.009007, 0.003717],
                "erases": [True, True, True, False],
            },
        ),
        # A tie at +143: northline (first) is best and kestrel stays in the consensus;
        # without northline, kestrel is the best.
        (
            _home(
                [
                    aged("northline", 143, -170, 60),
                    aged("kestrel", 143, -165, 120),
                    aged("summit", 140, -168, 180),
                    aged("blueharbor", 135, -160, 240),
                ]
            ),
            {
                "best_book_key": "northline",
                "roles": ["best", "consensus", "consensus", "consensus"],
                "best_without_keys": ["kestrel", "northline", "northline", "northline"],
            },
        ),
        # A quote 30 s ahead of the clock (within the 60 s allowance) is 0 s old; one with
        # microseconds 60.25 s old is 60 s old, and its text is kept as given.
        (
            _home(
                [
                    ml("northline", 150, -190, at="2026-03-14T19:30:30Z"),
                    ml("cardinal", 120, -140, at="2026-03-14T19:28:59.750000Z"),
                    aged("summit", 118, -138, 180),
                    aged("kestrel", 122, -142, 240),
                ]
            ),
            {
                "age_seconds": [0, 60, 180, 240],
                "last_updated": [
                    "2026-03-14T19:30:30Z",
                    "2026-03-14T19:28:59.750000Z",
                    "2026-03-14T19:27:00Z",
                    "2026-03-14T19:26:00Z",
                ],
            },
        ),
        # The best book's removal leaves an edge just below 0 (+128: erases) and just above
        # 0 (+129: 0.437977 x 2.29 - 1 = 0.002966, holds).
        (
            _home(_near_zero(128)),
            {
                "edge_without": [-0.001414, 0.094941, 0.067946, 0.064835, 0.071006],
                "erases": [True, False, False, False, False],
            },
        ),
        (
            _home(_near_zero(129)),
            {
                "edge_without": [0.002966, 0.094941, 0.067067, 0.063956, 0.070128],
                "erases": [False, False, False, False, False],
                "fragile": False,
            },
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
    "prop.trend_stress": [
        # The seeded pattern of every league (F10), against 24.5: games 1 to 5 O* O* O U O,
        # then 8 O and 7 U, then 8 O and 12 U. Recent 4/5 against 20/40; dropping a hit
        # gives 3/4 (0.05), dropping a miss 4/4 (0.2): material. Without the two games past
        # regulation 2/3 against 18/38: 0.1333 lower, material.
        (
            _trend_case(PATTERN_ROWS, "5"),
            {**TREND_EXPECTED["window_5"][2], "line": 24.5, "material_change": 0.1},
        ),
        # Window 20: 12/20; drops give 11/19 and 12/19 and older drops leave 0.6 above
        # 19/39 or 20/39; without overtime 10/18 against 18/38: nothing material.
        (_trend_case(PATTERN_ROWS, "20"), TREND_EXPECTED["window_20"][2]),
        # The same log with every marker false: the overtime check changes nothing.
        (_trend_case(PATTERN_NO_MARKERS, "5"), TREND_EXPECTED["window_5_no_markers"][2]),
        # The window is the whole log: one sample, level with itself (no side to keep).
        (_trend_case(PATTERN_ROWS, "season"), TREND_EXPECTED["season"][2]),
        # No offers: graded on the season median (22 and 26: 24, truncated, plus 0.5).
        (
            {**_trend_case(PATTERN_ROWS, "5"), "offers": []},
            {"line": 24.5, "verdict": "fragile_both"},
        ),
        # No graded game.
        (
            _trend_case([], "10"),
            {
                "verdict": "no_games",
                "recent_rate": None,
                "baseline_ci_low": None,
                "same_games": True,
                "loo_flag": None,
                "loo_baseline_rate_low": None,
                "ot_reported": True,
                "ot_recent_games": 0,
                "ot_flag": None,
            },
        ),
        # One graded game: dropping it leaves no recent game; no rate with one fewer.
        (
            _trend_case(trend("O"), "5"),
            {"loo_flag": True, "loo_rate_low": None, "loo_rate_high": None},
        ),
        # Pushes leave the samples and the shared count.
        (
            _trend_case(trend("OPUOO", older="PU"), "5"),
            {
                "recent_over_count": 3,
                "recent_sample_size": 4,
                "baseline_sample_size": 5,
                "shared_games": 4,
            },
        ),
        # Two entries of one event are two games.
        (
            _trend_case(
                [["x", True, "t_a", 30.0, False], ["x", False, "t_a", 10.0, False], *trend("OOO")],
                "5",
            ),
            {"recent_sample_size": 5, "shared_games": 5},
        ),
        # 9 of 10: dropping the miss is a change of exactly 1/10: material.
        (_trend_case(trend("OOOOOOOOOU"), "10"), {"loo_flag": True, "loo_rate_low": 0.8889}),
        # 10 of 11: dropping the miss is 1/11, and recent equals baseline: nothing material.
        (_trend_case(trend("OOOOOOOOOOU"), "20"), {"loo_flag": False, "verdict": "holds"}),
        # Recent 6/10 against 23/40; dropping a hit gives 5/9 = 0.5556 against 22/39 =
        # 0.5641: the trend is erased.
        (
            _trend_case(trend("OOOOOOUUUU", older="O" * 17 + "U" * 13), "10"),
            {"recent_rate": 0.6, "baseline_rate": 0.575, "loo_flag": True},
        ),
        # One older game without a marker: the overtime check cannot be made.
        (
            _trend_case(trend("OOOOO", older="UUUUU", overtime="-------?"), "5"),
            {
                "ot_reported": False,
                "ot_unknown_games": 1,
                "ot_recent_rate": None,
                "ot_flag": None,
                "verdict": "holds_ot_unknown",
            },
        ),
        # Home games only (even positions, all over).
        (
            _trend_case(trend("OUOUOUOUOU"), "5", split="home"),
            {"recent_over_count": 5, "baseline_sample_size": 5, "same_games": True},
        ),
        # (a) Recent 12/20 against 12/21: only dropping the older miss (0.6 against 12/20)
        # erases the trend.
        (
            _trend_case(trend("O" * 12 + "U" * 8, older="U"), "20"),
            {
                "loo_flag": True,
                "loo_rate_low": 0.5789,
                "loo_rate_high": 0.6316,
                "loo_baseline_rate_low": 0.55,
                "loo_baseline_rate_high": 0.6,
                "verdict": "fragile_loo",
            },
        ),
        # (b) Recent 6/10 against 15/27: a dropped game leaves both samples, so nothing is
        # material (dropped from the recent sample only, 5/9 would equal 15/27).
        (
            _trend_case(trend("OOOOOOUUUU", older="O" * 9 + "U" * 8), "10"),
            {
                "loo_flag": False,
                "loo_rate_low": 0.5556,
                "loo_rate_high": 0.6667,
                "loo_baseline_rate_low": 0.5385,
                "loo_baseline_rate_high": 0.5769,
                "verdict": "holds",
            },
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
    # ------------------------------------------------------------ Dollar View (F06)
    "dollars.best_moneyline": [
        (
            {"event": UPCOMING, "quotes": MIXED, "clock": UP},
            {
                "home": vs(130.0, 135.56, 2.36, 0.424526),
                "away": vs(68.97, 73.77, 2.76, 0.575474),
                "draw": None,
            },
        ),
        (
            {"event": UPCOMING, "quotes": SOCCER, "clock": UP},
            {
                "home": vs(155.0, 168.68, 5.09, 0.372192),
                "away": vs(180.0, 195.31, 5.18, 0.338631),
                "draw": vs(230.0, 245.81, 4.57, 0.289177),
            },
        ),
        (
            {"event": UPCOMING, "quotes": DOLLAR_ODDS, "clock": UP},
            {
                "home": vs(90.91, 95.74, 2.47, 0.51087),
                "away": vs(100.0, 104.44, 2.17, 0.48913),
                "draw": None,
            },
        ),
        (
            {"event": {"status": "final", "score": [101, 99]}, "quotes": [], "clock": FINAL},
            {"home": None, "away": None, "draw": None},
        ),
        (
            {"event": UPCOMING, "quotes": [ml("a", -110, -110)], "clock": UP},
            {"home": unpriced(90.91, "thin_consensus", books=1)},
        ),
    ],
    "dollars.book_rows": [
        (
            {"quotes": TIE, "clock": UP, "market": "moneyline"},
            {"best": [vs(143.0, 151.58, 3.41, 0.39749, 3), vs(60.61, 65.97, 3.23, 0.60251, 3)]},
        ),
        (
            {"quotes": EVEN, "clock": UP, "market": "moneyline"},
            {"best": [vs(90.91, 100.0, 4.55, 0.5), vs(90.91, 100.0, 4.55, 0.5)]},
        ),
        (
            {"quotes": DOLLAR_ODDS, "clock": UP, "market": "moneyline"},
            {
                "rows": [
                    [vs(83.33, 95.74, 6.34, 0.51087), vs(100.0, 104.44, 2.17, 0.48913)],
                    [vs(90.91, 95.74, 2.47, 0.51087), vs(90.91, 104.44, 6.62, 0.48913)],
                    [unpriced(95.24, "not_compared"), unpriced(86.96, "not_compared")],
                ],
                "consensus": [
                    vs(95.74, 95.74, 0.0, 0.51087),
                    vs(104.44, 104.44, 0.0, 0.48913),
                ],
                "best": [vs(90.91, 95.74, 2.47, 0.51087), vs(100.0, 104.44, 2.17, 0.48913)],
            },
        ),
        (
            {
                "quotes": [ml("a", -110, -110), ml("b", -120, 100, at=OLD)],
                "clock": UP,
                "market": "moneyline",
            },
            {
                "rows": [
                    [unpriced(90.91, "thin_consensus", 1), unpriced(90.91, "thin_consensus", 1)],
                    [unpriced(83.33, "thin_consensus", 1), unpriced(100.0, "thin_consensus", 1)],
                ],
                "consensus": [
                    unpriced(None, "thin_consensus", 1),
                    unpriced(None, "thin_consensus", 1),
                ],
            },
        ),
        (
            {"quotes": MIXED, "clock": UP, "market": "moneyline"},
            {"consensus": [vs(135.56, 135.56, 0.0, 0.424526), vs(73.77, 73.77, 0.0, 0.575474)]},
        ),
    ],
    "dollars.value_row": [
        (
            {
                "quotes": [ml("a", 130, -150), ml("b", -110, -110), ml("c", -105, -105)],
                "clock": UP,
                "market": "moneyline",
                "line": None,
                "keys": "home|away",
                "outcome": "home",
            },
            {"best_price": vs(130.0, 100.0, -15.0, 0.5)},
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
            {"best_price": vs(130.0, 111.24, -8.88, 0.473389, 3)},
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
            {"best_price": vs(94.34, 101.62, 3.61, 0.495987, 3)},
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
            {"best_price": vs(92.59, 97.18, 2.33, 0.507152, 3)},
        ),
        (
            {
                "quotes": DOLLAR_VALUE,
                "clock": UP,
                "market": "moneyline",
                "line": None,
                "keys": "home|away",
                "outcome": "away",
            },
            {"best_price": vs(105.0, 100.0, -2.5, 0.5)},
        ),
        (
            # Book a quotes the spread on two lines; its -3.5 quote (listed first) must not
            # lend its home price (-150) to the -4.5 row, whose best price is a's +130.
            {
                "quotes": [
                    spread("a", -3.5, -150, 120),
                    spread("a", -4.5, 130, -150),
                    spread("b", -4.5, -110, -110),
                    spread("c", -4.5, -105, -105),
                ],
                "clock": UP,
                "market": "spread",
                "line": -4.5,
                "keys": "home|away",
                "outcome": "home",
            },
            {"best_price": vs(130.0, 100.0, -15.0, 0.5)},
        ),
    ],
    "dollars.prop_offers": [
        # One open offer on the line: a consensus of 1 is too thin to price.
        (
            {
                "offers": [offer("a", 18.5, -110, -110), offer("b", 19.5, 100, -120, at=OLD)],
                "clock": UP,
            },
            {
                "best_over": unpriced(90.91, "thin_consensus", 1),
                "under": [
                    unpriced(90.91, "thin_consensus", 1),
                    unpriced(83.33, "thin_consensus", 1),
                ],
            },
        ),
        # Two offers on the line, one with no under: the consensus needs both sides, so it
        # has 1 book; the offer with both sides is still too thin.
        (
            {"offers": [offer("a", 18.5, -110, -110), offer("b", 18.5, 100, None)], "clock": UP},
            {
                "over": [
                    unpriced(90.91, "thin_consensus", 1),
                    unpriced(100.0, "thin_consensus", 1),
                ],
                "under": [unpriced(90.91, "thin_consensus", 1), None],
            },
        ),
        (
            {"offers": [offer("a", 18.5, -110, -110), offer("b", 18.5, 100, -120)], "clock": UP},
            {
                "best_over": vs(100.0, 104.44, 2.17, 0.48913),
                "best_under": vs(90.91, 95.74, 2.47, 0.51087),
            },
        ),
        (
            {"offers": OFFERS, "clock": UP},
            {
                "over": [
                    vs(90.91, 108.39, 8.39, 0.479878, 3),
                    vs(105.0, 108.39, 1.63, 0.479878, 3),
                    unpriced(120.0, "not_compared", 3),
                    vs(105.0, 108.39, 1.63, 0.479878, 3),
                    None,
                ],
                "under": [
                    vs(90.91, 92.26, 0.7, 0.520122, 3),
                    vs(80.0, 92.26, 6.38, 0.520122, 3),
                    unpriced(66.67, "not_compared", 3),
                    vs(83.33, 92.26, 4.64, 0.520122, 3),
                    None,
                ],
                "best_over": vs(105.0, 108.39, 1.63, 0.479878, 3),
                "best_under": vs(90.91, 92.26, 0.7, 0.520122, 3),
            },
        ),
        (
            {"offers": OFFERS_NO_LINE, "clock": UP},
            {
                "over": [None, unpriced(90.91, "thin_consensus", 0)],
                "under": [None, unpriced(90.91, "thin_consensus", 0)],
                "best_over": None,
                "best_under": None,
            },
        ),
    ],
    "dollars.bet_price": [
        ({"price": "2.500000"}, {"price": dv(150.0, reason="not_kept")}),
        ({"price": "9999999999.999999"}, {"price": dv(999999999900.0, reason="not_kept")}),
        ({"price": "4.772728"}, {"price": dv(377.27, reason="not_kept")}),
        ({"price": "1.909091"}, {"price": dv(90.91, reason="not_kept")}),
        # A row from before the storage checks reads as 1.000001: 0.0001 dollars, 0.00.
        ({"price": "1.000000"}, {"price": dv(0.0, reason="not_kept")}),
    ],
    "dollars.bet_legs": [
        # A row from before the storage checks: 1.000000 reads as 1.000001.
        (
            {"bet": OLD_ROW},
            {"legs": [dv(0.0, reason="not_kept")], "closing_legs": [dv(0.0, reason="not_kept")]},
        ),
        ({"bet": bet("10.00", "3.000000", [])}, {"legs": [], "closing_legs": []}),
        (
            {"bet": bet("5.00", "1.952381", [[0, "1.952381", "2.050000", "-3.50", None]])},
            {
                "legs": [dv(95.24, reason="not_kept")],
                "closing_legs": [dv(105.0, reason="not_kept")],
            },
        ),
        (
            {"bet": PARLAY},
            {
                "legs": [dv(90.91, reason="not_kept"), dv(150.0, reason="not_kept")],
                "closing_legs": [dv(83.33, reason="not_kept"), dv(140.0, reason="not_kept")],
            },
        ),
        ({"bet": SINGLE}, {"legs": [dv(150.0, reason="not_kept")], "closing_legs": [None]}),
    ],
    "dollars.calc_convert": [
        (_calc("+250"), {"price": dv(250.0, reason="no_fair_price")}),
        (_calc("+150"), {"price": dv(150.0, reason="no_fair_price")}),
        (_calc(-110), {"price": dv(90.91, reason="no_fair_price")}),
        (_calc("10/11", "fractional"), {"price": dv(90.91, reason="no_fair_price")}),
        (_calc(1.001, "decimal"), {"price": dv(0.1, reason="no_fair_price")}),
    ],
    "dollars.calc_no_vig": [
        (
            {"request": {"odds": [2.0, 2.0], "odds_format": "decimal", "labels": ["A", "B"]}},
            {
                "prices": [
                    dv(100.0, 100.0, 0.0, 0.5, basis="entered_prices"),
                    dv(100.0, 100.0, 0.0, 0.5, basis="entered_prices"),
                ]
            },
        ),
        (
            {"request": {"odds": ["1/1", "4/5"], "odds_format": "fractional", "labels": None}},
            {
                "fair_prices": [
                    dv(111.11, 111.11, 0.0, 0.473684, basis="entered_prices"),
                    dv(90.0, 90.0, 0.0, 0.526316, basis="entered_prices"),
                ]
            },
        ),
        (
            {"request": {"odds": [-200, 170], "odds_format": "american", "labels": None}},
            {
                "prices": [
                    dv(50.0, 55.56, 3.57, 0.642857, basis="entered_prices"),
                    dv(170.0, 180.0, 3.57, 0.357143, basis="entered_prices"),
                ]
            },
        ),
        (
            {"request": {"odds": [-110, -110], "odds_format": "american", "labels": None}},
            {
                "prices": [
                    dv(90.91, 100.0, 4.55, 0.5, basis="entered_prices"),
                    dv(90.91, 100.0, 4.55, 0.5, basis="entered_prices"),
                ],
                "fair_prices": [
                    dv(100.0, 100.0, 0.0, 0.5, basis="entered_prices"),
                    dv(100.0, 100.0, 0.0, 0.5, basis="entered_prices"),
                ],
            },
        ),
        (
            {"request": {"odds": [150, 240, 190], "odds_format": "american", "labels": None}},
            {
                "prices": [
                    dv(150.0, 159.74, 3.75, 0.385006, basis="entered_prices"),
                    dv(240.0, 253.24, 3.75, 0.283093, basis="entered_prices"),
                    dv(190.0, 201.29, 3.75, 0.331902, basis="entered_prices"),
                ]
            },
        ),
        # Long shots (review round 1): the fair price shown is +88747 (decimal 888.4725), so
        # its dollars are 88747.25, not 100 x (1/0.001126 - 1) = 88709.95 from the printed
        # probability. Exact no-vig: q = (1/887.36... ) share = 0.00112552720...
        (
            {
                "request": {
                    "odds": ["+88736", "-100000"],
                    "odds_format": "american",
                    "labels": None,
                }
            },
            {
                "prices": [
                    dv(88736.0, 88747.25, 0.01, 0.001126, basis="entered_prices"),
                    dv(0.1, 0.11, 0.01, 0.998874, basis="entered_prices"),
                ],
                "fair_prices": [
                    dv(88747.25, 88747.25, 0.0, 0.001126, basis="entered_prices"),
                    dv(0.11, 0.11, 0.0, 0.998874, basis="entered_prices"),
                ],
            },
        ),
        (
            {"request": {"odds": ["900", "1.001"], "odds_format": "decimal", "labels": None}},
            {
                "prices": [
                    dv(89900.0, 89910.09, 0.01, 0.001111, basis="entered_prices"),
                    dv(0.1, 0.11, 0.01, 0.998889, basis="entered_prices"),
                ],
                "fair_prices": [
                    dv(89910.09, 89910.09, 0.0, 0.001111, basis="entered_prices"),
                    dv(0.11, 0.11, 0.0, 0.998889, basis="entered_prices"),
                ],
            },
        ),
    ],
    "dollars.calc_ev": [
        (
            {
                "request": {
                    "odds": 2.0,
                    "odds_format": "decimal",
                    "win_probability": 0.5,
                    "stake": 1.0,
                }
            },
            {"price": dv(100.0, 100.0, 0.0, 0.5, basis="entered_probability")},
        ),
        (
            {
                "request": {
                    "odds": "1/4",
                    "odds_format": "fractional",
                    "win_probability": 0.9,
                    "stake": 1.0,
                }
            },
            {"price": dv(25.0, 11.11, -12.5, 0.9, basis="entered_probability")},
        ),
        (
            {
                "request": {
                    "odds": "+150",
                    "odds_format": "american",
                    "win_probability": 0.45,
                    "stake": 1.0,
                }
            },
            {"price": dv(150.0, 122.22, -12.5, 0.45, basis="entered_probability")},
        ),
        # Ties at the half cent, in exact arithmetic: 0.005 and 49.995.
        (
            {
                "request": {
                    "odds": -150,
                    "odds_format": "american",
                    "win_probability": 0.59997,
                    "stake": 1.0,
                }
            },
            {"price": dv(66.67, 66.68, 0.01, 0.59997, basis="entered_probability")},
        ),
        (
            {
                "request": {
                    "odds": -150,
                    "odds_format": "american",
                    "win_probability": 0.30003,
                    "stake": 1.0,
                }
            },
            {"price": dv(66.67, 233.3, 50.0, 0.30003, basis="entered_probability")},
        ),
        # The bound (review round 2): the fair price 1/p may be at most MAX_DECIMAL_ODDS
        # (9999999999.999999), like every calculator price. 1/1.0000001e-10 = 9999999000.0001
        # is inside it: fair_won 100 x 9999998999.0001 = 999999899900.01, cost
        # 100 x (1 - 2 x 1.0000001e-10) = 99.99999998 -> 100.00.
        (
            {
                "request": {
                    "odds": 2.0,
                    "odds_format": "decimal",
                    "win_probability": 1.0000001e-10,
                    "stake": 1.0,
                }
            },
            {
                "price": dv(
                    100.0, 999999899900.01, 100.0, 1.0000001e-10, basis="entered_probability"
                )
            },
        ),
        # 1/1e-310 is far beyond it (and beyond the largest float): not priced, never inf.
        (
            {
                "request": {
                    "odds": "+150",
                    "odds_format": "american",
                    "win_probability": 1e-310,
                    "stake": 100.0,
                }
            },
            {"price": dv(150.0, basis="entered_probability", reason="probability_out_of_range")},
        ),
    ],
    "dollars.calc_parlay": [
        (
            {
                "request": {
                    "legs": [_leg(200, None, 0.3), _leg(-200, None, None, "push")],
                    "stake": 5.0,
                }
            },
            {
                "legs": [
                    dv(200.0, 233.33, 10.0, 0.3, basis="entered_probability"),
                    dv(50.0, reason="no_fair_price"),
                ],
                "combined": dv(200.0, 233.33, 10.0, 0.3, basis="entered_probability"),
            },
        ),
        (
            {"request": {"legs": [_leg(-110, "e1", 0.55), _leg(150, "e2", 0.42)], "stake": 20.0}},
            {
                "legs": [
                    dv(90.91, 81.82, -5.0, 0.55, basis="entered_probability"),
                    dv(150.0, 138.1, -5.0, 0.42, basis="entered_probability"),
                ],
                "combined": dv(377.27, 332.9, -10.25, 0.231, basis="entered_probability"),
            },
        ),
        (
            # The combined probability 1.024e-7 prints as 0.0; the amounts use the exact
            # product of the probabilities entered: 0.2**10 x 5**10 = 1, so the cost is 0.
            {"request": {"legs": [_leg(400, f"e{i}", 0.2) for i in range(10)], "stake": None}},
            {"combined": dv(976562400.0, 976562400.0, 0.0, 0.0, basis="entered_probability")},
        ),
        (
            # 0.15**4 = 0.00050625 exactly (printed 0.000506): 625 x 0.00050625 = 0.31640625,
            # cost 68.359375 -> 68.36; fair_won 100 x (1/0.00050625 - 1) = 197430.864... .
            {"request": {"legs": [_leg(400, f"e{i}", 0.15) for i in range(4)], "stake": None}},
            {
                "legs": [dv(400.0, 566.67, 25.0, 0.15, basis="entered_probability")] * 4,
                "combined": dv(62400.0, 197430.86, 68.36, 0.000506, basis="entered_probability"),
            },
        ),
        (
            {"request": {"legs": [_leg(-110, None, None, "void")], "stake": 10.0}},
            {"legs": [dv(90.91, reason="no_fair_price")], "combined": None},
        ),
        # The bound: each leg's fair price 1/1e-5 is priced (fair_won 100 x 99999 = 9999900,
        # cost 100 x (1 - 2.5e-5) = 99.9975 -> 100.00), the product 1e-10 is not (1/1e-10 =
        # 10^10 is longer than MAX_DECIMAL_ODDS); the combined price 2.5 x 2.5 is.
        (
            {"request": {"legs": [_leg(150, "e1", 1e-5), _leg(150, "e2", 1e-5)], "stake": None}},
            {
                "legs": [dv(150.0, 9999900.0, 100.0, 1e-5, basis="entered_probability")] * 2,
                "combined": dv(
                    525.0, basis="entered_probability", reason="probability_out_of_range"
                ),
            },
        ),
        # Review round 2's case: 1e-200 x 1e-200 used to restate at an infinite fair_won.
        (
            {
                "request": {
                    "legs": [_leg(150, "e1", 1e-200), _leg(150, "e2", 1e-200)],
                    "stake": None,
                }
            },
            {
                "legs": [dv(150.0, basis="entered_probability", reason="probability_out_of_range")]
                * 2,
                "combined": dv(
                    525.0, basis="entered_probability", reason="probability_out_of_range"
                ),
            },
        ),
        (
            {"request": {"legs": [_leg(-110, None, None), _leg(150, None, None)], "stake": None}},
            {"combined": dv(377.27, reason="no_fair_price")},
        ),
    ],
    "dollars.calc_clv": [
        (
            {
                "request": {
                    "odds": 2.0,
                    "closing_odds": 2.0,
                    "closing_opposite_odds": 2.0,
                    "odds_format": "decimal",
                }
            },
            {
                "price": dv(100.0, 100.0, 0.0, 0.5, basis="entered_prices"),
                "closing_price": dv(100.0, 100.0, 0.0, 0.5, basis="entered_prices"),
            },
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
            {
                "price": dv(100.0, 90.0, -5.26, 0.526316, basis="entered_prices"),
                "closing_price": dv(80.0, 90.0, 5.26, 0.526316, basis="entered_prices"),
            },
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
            {
                "price": dv(80.0, reason="no_fair_price"),
                "closing_price": dv(100.0, reason="no_fair_price"),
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
            {
                "price": dv(95.24, 91.67, -1.86, 0.521739, basis="entered_prices"),
                "closing_price": dv(83.33, 91.67, 4.35, 0.521739, basis="entered_prices"),
            },
        ),
        (
            # A long-shot close: the unrounded no-vig closing probability (0.0011109865...),
            # not the printed 0.001111, prices the cost: 1/0.001111 would give 89909.0.
            {
                "request": {
                    "odds": 1000,
                    "closing_odds": 900,
                    "closing_opposite_odds": 1.001,
                    "odds_format": "decimal",
                }
            },
            {
                "price": dv(99900.0, 89910.09, -11.1, 0.001111, basis="entered_prices"),
                "closing_price": dv(89900.0, 89910.09, 0.01, 0.001111, basis="entered_prices"),
            },
        ),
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
                "price": dv(120.0, reason="no_fair_price"),
                "closing_price": dv(100.0, reason="no_fair_price"),
            },
        ),
    ],
    # ------------------------------------------------------- open scorecards (F12)
    "scorecard.value_flag": [
        # The critic's case: away flagged in the group keyed -3.5, so its own line is +3.5.
        # Consensus of northline and cardinal (-110/-110): 0.5; edge 2.05 x 0.5 - 1. Final
        # 100-98: 98 + 3.5 > 100, won (graded with the group key -3.5 it would be lost).
        # Close: the same three books; blueharbor's no-vig away is
        # (100/205) / (125/225 + 100/205) = 0.467528, mean (0.5 + 0.5 + 0.467528) / 3.
        (
            {"flag": _flag("spread", "home|away", "away", -3.5, _CRITIC, _CRITIC, (100, 98))},
            {
                "book_key": "blueharbor",
                "line": 3.5,
                "consensus_probability": 0.5,
                "books_in_consensus": 2,
                "edge": 0.025,
                "closing_probability": 0.489177,
                "closing_books": 3,
                "clv": 0.002813,
                "beat_close": True,
                "closing_reason": None,
                "result": "won",
            },
        ),
        # A home spread: summit -3.5 at +105; final 100-98: 100 - 3.5 < 98, lost. No close.
        (
            {"flag": _flag("spread", "home|away", "home", -3.5, _HOME_SPREAD, None, (100, 98))},
            {
                "book_key": "summit",
                "line": -3.5,
                "edge": 0.025,
                "closing_probability": None,
                "clv": None,
                "beat_close": None,
                "closing_reason": "no_closing_capture",
                "result": "lost",
            },
        ),
        # A total over on a whole line, 220: kestrel +110 against 0.5, edge 0.05; final
        # 110-110 = 220, a push. At the close the books quote 221 only.
        (
            {
                "flag": _flag(
                    "total", "over|under", "over", 220.0, _OVER_220, _TOTAL_221, (110, 110)
                )
            },
            {
                "book_key": "kestrel",
                "line": 220.0,
                "edge": 0.05,
                "closing_reason": "line_not_quoted_at_close",
                "result": "push",
            },
        ),
        # A total under, 220.5: kestrel +110; final 100-105 = 205, won. One book at the close.
        (
            {
                "flag": _flag(
                    "total", "over|under", "under", 220.5, _UNDER, _ONE_BOOK_TOTAL, (100, 105)
                )
            },
            {
                "book_key": "kestrel",
                "line": 220.5,
                "edge": 0.05,
                "closing_probability": None,
                "closing_books": None,
                "closing_reason": "too_few_books_at_close",
                "result": "won",
            },
        ),
        # A two-way moneyline tie pushes; no final score gives no result.
        (
            {"flag": _flag("moneyline", "home|away", "home", None, _ML_FLAG, None, (99, 99))},
            {"book_key": "summit", "edge": 0.025, "result": "push"},
        ),
        (
            {"flag": _flag("moneyline", "home|away", "home", None, _ML_FLAG, _ML_FLAG, None)},
            {"result": None, "closing_reason": None, "closing_books": 3},
        ),
        # Three-way: the draw at oldmill +260 against the mean no-vig draw of two books at
        # 150/220/180, 0.292154; edge 3.6 x 0.292154 - 1. A 1-1 final: the draw won.
        (
            {"flag": _flag("moneyline", "home|draw|away", "draw", None, _THREE, None, (1, 1))},
            {
                "book_key": "oldmill",
                "consensus_probability": 0.292154,
                "edge": 0.051753,
                "result": "won",
            },
        ),
        # Three-way, home flagged (kestrel +170), 1-1 final: lost (no push on a draw).
        (
            {"flag": _flag("moneyline", "home|draw|away", "home", None, _THREE_HOME, None, (1, 1))},
            {"book_key": "kestrel", "result": "lost"},
        ),
        # An EV above zero that rounds to 0.0: consensus (101/-260, 126/-110) = 0.432901,
        # 2.31 x 0.432901... - 1 = 3.7e-7. Stored as 0.0, never refused.
        (
            {"flag": _flag("moneyline", "home|away", "home", None, _EDGE_ZERO, None, None)},
            {"book_key": "summit", "consensus_probability": 0.432901, "edge": 0.0},
        ),
    ],
    "scorecard.series_summary": [
        # 30 records, one per game: the clustered standard error equals the independent one.
        # CLV +0.02 x 18 and -0.01 x 12: mean 0.008, s = 0.014948, 1.96 s / sqrt(30) =
        # 0.005349. Beat 18/30: Wilson 0.423201 to 0.754096. Bin 0.4-0.6: 16/30 won,
        # Wilson 0.36142 to 0.697679. Edge 0.01 on every record: no spread, so the interval
        # is the mean.
        (
            {"facts": _facts_one_per_game(), **_SUMMARY_ARGS},
            {
                "records": 30,
                "games": 30,
                "clv_n": 30,
                "clv_games": 30,
                "clv_mean": 0.008,
                "clv_ci_low": 0.002651,
                "clv_ci_high": 0.013349,
                "beat_n": 30,
                "beat_count": 18,
                "beat_rate": 0.6,
                "beat_ci_low": 0.423201,
                "beat_ci_high": 0.754096,
                "edge_mean": 0.01,
                "edge_ci_low": 0.01,
                "edge_ci_high": 0.01,
                "won": 16,
                "lost": 14,
                "bin_n": [0, 0, 30, 0, 0],
                "bin_games": [0, 0, 30, 0, 0],
                "bin_mean_predicted": [None, None, 0.5, None, None],
                "bin_won": [0, 0, 16, 0, 0],
                "bin_rate": [None, None, 0.533333, None, None],
                "bin_ci_low": [None, None, 0.36142, None, None],
                "bin_ci_high": [None, None, 0.697679, None, None],
            },
        ),
        # The same 30 games with each record twice (perfectly correlated inside a game): 60
        # records. The independent interval would be 0.008 +/- 1.96 x 0.001913; the
        # clustered one is wider, sqrt(30/29 x 4 x 0.00648) / 60 = 0.002729, the interval of
        # the case above. Beat: clustered variance 30/29 x 28.8 / 3600 = 0.008276 against the
        # independent 0.24 / 59: design effect 2.034483, effective size 29.4915, so Wilson at
        # 29.4915 (the independent Wilson at 60 would be 0.473658 to 0.714307).
        (
            {"facts": _facts_doubled(), **_SUMMARY_ARGS},
            {
                "records": 60,
                "games": 30,
                "clv_n": 60,
                "clv_mean": 0.008,
                "clv_ci_low": 0.002651,
                "clv_ci_high": 0.013349,
                "beat_rate": 0.6,
                "beat_ci_low": 0.421764,
                "beat_ci_high": 0.755186,
            },
        ),
        # 40 records from 2 games: every figure withheld, its n and games still given.
        (
            {"facts": _facts_in_games(40, 2), **_SUMMARY_ARGS},
            {
                "records": 40,
                "games": 2,
                "clv_n": 40,
                "clv_games": 2,
                "clv_mean": None,
                "clv_ci_low": None,
                "beat_rate": None,
                "edge_mean": None,
                "bin_rate": [None, None, None, None, None],
            },
        ),
        # 29 records in 29 games: withheld; reasons and missing results are counted.
        (
            {"facts": _facts_in_games(29, 29, reasons=True), **_SUMMARY_ARGS},
            {
                "records": 29,
                "games": 29,
                "edge_mean": None,
                "no_closing_capture": 10,
                "line_not_quoted_at_close": 10,
                "too_few_books_at_close": 9,
                "clv_n": 0,
                "beat_count": 0,
                "no_result": 29,
            },
        ),
        # No records at all.
        (
            {"facts": [], **_SUMMARY_ARGS},
            {"records": 0, "games": 0, "clv_n": 0, "edge_mean": None, "won": 0},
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

# F14: the median stake, rounded to the cent half up.
CURATED["onboarding.unit_size"] = [
    ({"stakes": []}, {"unit_size": None, "sample_size": 0, "reason": "no_stakes"}),
    ({"stakes": ["20.00"]}, {"unit_size": 20.0, "sample_size": 1, "reason": None}),
    # The fixture's ten stakes, sorted 10, 12, 15, 20, 20, 25, 25, 30, 35, 40: (20 + 25) / 2.
    (
        {
            "stakes": [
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
        },
        {"unit_size": 22.5, "sample_size": 10, "reason": None},
    ),
    # (0.01 + 0.02) / 2 = 0.015: 0.02 by half up and by half even alike.
    ({"stakes": ["0.01", "0.02"]}, {"unit_size": 0.02, "sample_size": 2}),
    # (0.02 + 0.03) / 2 = 0.025: half up gives 0.03, half even would give 0.02.
    ({"stakes": ["0.02", "0.03"]}, {"unit_size": 0.03, "sample_size": 2, "reason": None}),
    ({"stakes": ["5.00", "9.00", "7.00"]}, {"unit_size": 7.0, "sample_size": 3}),
    ({"stakes": ["2000000.00"]}, {"unit_size": None, "sample_size": 1, "reason": "out_of_range"}),
    ({"stakes": ["1000000.00"]}, {"unit_size": 1000000.0, "reason": None}),
    ({"stakes": ["1000000.01"]}, {"unit_size": None, "reason": "out_of_range"}),
    ({"stakes": ["0.00"]}, {"unit_size": None, "reason": "out_of_range"}),
    # A median of 31 digits, more than a cent can be rounded at with 28 significant digits
    # (a pasted slip's stake can be that long): out of range, not an error.
    (
        {"stakes": ["1" + "0" * 30 + ".00"]},
        {"unit_size": None, "sample_size": 1, "reason": "out_of_range"},
    ),
    (
        {"stakes": ["5.00", "1" + "0" * 30 + ".00", "1" + "0" * 30 + ".00"]},
        {"unit_size": None, "sample_size": 3, "reason": "out_of_range"},
    ),
    # Half a cent above the ceiling: 1,000,000.005 rounds up to 1,000,000.01.
    ({"stakes": ["1000000.00", "1000000.01"]}, {"unit_size": None, "reason": "out_of_range"}),
]

# ------------------------------------------------------ tracker.tag_results (F15)
CURATED["tracker.tag_results"] = [
    # (a)
    ({"lines": TAG_A, "tags": ["t1"], "clv_method": "tracker.bet_clv@1"}, A_EXPECT),
    # (b) one more void bet: settled 31, counted 30, the same figures.
    (
        {
            "lines": [*TAG_A, _tag_line(30, "void", "0.00")],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {**A_EXPECT, "tags[*].settled": [31]},
    ),
    # (b2) one more void whose profit is 5.00: void money is left out.
    (
        {
            "lines": [*TAG_A, _tag_line(30, "void", "5.00")],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {**A_EXPECT, "tags[*].settled": [31]},
    ),
    # (b3) one more settled line without a recorded profit: unpriced 1.
    (
        {
            "lines": [*TAG_A, _tag_line(30, "won", None)],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {**A_EXPECT, "tags[*].settled": [31], "tags[*].unpriced": [1]},
    ),
    # A stake of 0.00 (a row from before the stake check) is unpriced too.
    (
        {
            "lines": [*TAG_A, _tag_line(30, "won", "0.00", stake="0.00")],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {**A_EXPECT, "tags[*].settled": [31], "tags[*].unpriced": [1]},
    ),
    # (g) 30 losses: R = -1, every e = 0: no range, status ok.
    (
        {
            "lines": [_tag_line(i, "lost", "-10.00") for i in range(30)],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {
            "tags[*].status": ["ok"],
            "tags[*].roi": [-1.0],
            "tags[*].interval_status": ["no_spread"],
            "tags[*].roi_low": [None],
            "tags[*].roi_high": [None],
        },
    ),
    # (h) 30 wins at -300 (stake 30.00, profit 10.00): R = 1/3, which no decimal holds
    # exactly; every e = 10 - 30/3 = 0 in exact arithmetic: no range.
    (
        {
            "lines": [_tag_line(i, "won", "10.00", stake="30.00") for i in range(30)],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {
            "tags[*].status": ["ok"],
            "tags[*].staked": [900.0],
            "tags[*].profit": [300.0],
            "tags[*].roi": [0.333333],
            "tags[*].interval_status": ["no_spread"],
            "tags[*].roi_low": [None],
            "tags[*].roi_high": [None],
        },
    ),
    # (h2) the same price at two stakes, 30.00 to win 10.00 and 60.00 to win 20.00 (15
    # of each): R = 450/1350 = 1/3, every e = 0: no range.
    (
        {
            "lines": [
                _tag_line(i, "won", ("10.00", "20.00")[i % 2], stake=("30.00", "60.00")[i % 2])
                for i in range(30)
            ],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {
            "tags[*].status": ["ok"],
            "tags[*].staked": [1350.0],
            "tags[*].profit": [450.0],
            "tags[*].roi": [0.333333],
            "tags[*].interval_status": ["no_spread"],
            "tags[*].roi_low": [None],
            "tags[*].roi_high": [None],
        },
    ),
    # (c) 29 counted and 1 void: not enough data, every money figure null.
    (
        {
            "lines": [*TAG_A[:29], _tag_line(29, "void", "0.00")],
            "tags": ["t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {
            "tags[*].settled": [30],
            "tags[*].counted": [29],
            "tags[*].status": ["not_enough_data"],
            "tags[*].staked": [None],
            "tags[*].profit": [None],
            "tags[*].roi": [None],
            "tags[*].interval_status": [None],
            "tags[*].roi_low": [None],
            "tags[*].roi_high": [None],
        },
    ),
    # (d) CLV over 30 lines; and 29 such lines: null.
    (
        {"lines": TAG_D, "tags": ["t1"], "clv_method": "tracker.bet_clv@1"},
        {
            "tags[*].clv_sample": [30],
            "tags[*].clv_status": ["ok"],
            "tags[*].avg_clv": [0.026316],
        },
    ),
    (
        {"lines": TAG_D[1:], "tags": ["t1"], "clv_method": "tracker.bet_clv@1"},
        {
            "tags[*].clv_sample": [29],
            "tags[*].clv_status": ["not_enough_data"],
            "tags[*].avg_clv": [None],
        },
    ),
    # The fixture's "Own model": counted 30, CLV sample 31, mean 0.025467.
    (
        {"lines": TAG_OWN, "tags": ["t1"], "clv_method": "tracker.bet_clv@1"},
        {
            "tags[*].counted": [30],
            "tags[*].clv_sample": [31],
            "tags[*].avg_clv": [0.025467],
            "tags[*].roi_low": [-0.363963],
        },
    ),
    # (e) the low end floored at -1.
    (
        {"lines": TAG_E, "tags": ["t1"], "clv_method": "tracker.bet_clv@1"},
        {
            "tags[*].profit": [-285.0],
            "tags[*].roi": [-0.95],
            "tags[*].roi_low": [-1.0],
            "tags[*].roi_high": [-0.852],
        },
    ),
    # (f) a tag with no lines, beside one with lines, in the order given.
    (
        {
            "lines": [_tag_line(0, "won", "10.00", tags=(1,))],
            "tags": ["empty", "t1"],
            "clv_method": "tracker.bet_clv@1",
        },
        {
            "tags[*].tag_id": ["empty", "t1"],
            "tags[*].settled": [0, 1],
            "tags[*].status": ["not_enough_data", "not_enough_data"],
        },
    ),
]
