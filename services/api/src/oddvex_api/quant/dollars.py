"""Dollar View (F06): a price restated per $100 risked.

For a price with exact decimal odds ``d`` and a fair probability ``p``:

* ``won = 100 x (d - 1)``: the profit on $100 if the bet wins;
* ``fair_won = 100 x (1/p - 1)``: the profit on $100 at the fair price;
* ``cost = 100 x (1 - p x d)``: the expected cost per $100 if ``p`` were the true
  probability. Positive: the price pays less than fair. Negative: it pays more.

Every amount is computed in exact rational arithmetic (``fractions.Fraction``) from
unrounded values and rounded once, half up (a tie away from zero), to the cent; ``-0.00`` is
written ``0.0``. ``d`` is exact: an American price ``A`` is ``1 + A/100`` or ``1 + 100/|A|``,
an entered decimal or fraction is read digit for digit, and a stored tracker price is its
column value. ``p`` is the exact value of the fair probability the screen works with, never
a figure rounded for print and then used again:

* the no-vig calculator: the fair price it shows is built from the decimal
  ``probability_to_decimal(q)`` of its unrounded no-vig probability ``q``; that decimal
  ``D`` is the fair price restated, and ``p = 1/D``, so the fair price's dollars and the
  fair price beside them are the same price;
* the CLV calculator: its unrounded no-vig closing probability;
* the parlay calculator: the exact product of the win probabilities entered for the
  counted legs (the combined probability before it is rounded to 6 places);
* a probability the user typed: as entered;
* the board screens (odds, games list, value, props): the consensus estimate as its method
  defines and prints it, at 6 places (``odds.consensus_probability``, the value row's
  ``consensus_probability``, the prop consensus below). These screens show no other fair
  price, so the printed consensus is the fair price.

``fair_probability`` is the fair probability as the answer prints it (6 places where the
screen rounds it); it is a label, and no amount is computed from a rounded figure.

The functions are total: a price that is not above 1, or longer than
``odds.MAX_DECIMAL_ODDS`` (the bound every calculator price has), gives
``price_out_of_range`` (no ``won``); a fair probability outside the open interval (0, 1),
or so close to 0 that its fair price ``1/p`` is longer than ``MAX_DECIMAL_ODDS`` (a win
probability under about 1e-10 typed into a calculator, or a parlay's product of them),
gives ``probability_out_of_range``; nothing here raises for a value it is given. Inside
those bounds every amount is at most about 10^12 dollars in size, so always a finite
number. When ``cannot_price`` is set, ``fair_won``, ``cost`` and
``fair_probability`` are null, and ``fair_books``, ``fair_basis`` and ``fair_as_of``
describe the fair price that was looked for (null when there is none: ``no_fair_price``,
``not_kept``).

The methods (``dollars.*``) each run the calculation of their screen on the same inputs
and restate its prices from the same exact values, so a price's dollars restate the price
beside them, and the fair price's dollars the fair price (or the consensus) the screen
shows. Pure: no clock, no I/O.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction
from typing import Any

from . import calculators as calc
from .clv import closing_line_value
from .market import (
    Clock,
    Quote,
    _value_groups,
    comparable,
    consensus_probability,
    rows_of,
    usable,
)
from .market import value_best_vs_consensus as _value
from .novig import no_vig
from .odds import _FRACTION_RE, MAX_DECIMAL_ODDS, probability_to_decimal
from .props import Offer, _judged
from .tracker_bets import shown_odds

#: Dollars every restatement is per.
RISKED = 100
#: Books a consensus estimate needs before a cost is priced against it. The value screen's
#: consensus already needs 2 other books (``quant.value.MIN_CONSENSUS_BOOKS``).
MIN_CONSENSUS_BOOKS = 2

#: What the fair price is.
BASES = ("consensus", "entered_prices", "entered_probability")
#: Why ``cost`` is null.
REASONS = (
    "thin_consensus",
    "not_compared",
    "no_fair_price",
    "not_kept",
    "probability_out_of_range",
    "price_out_of_range",
)
#: The keys of every restatement, in order.
KEYS = (
    "risked",
    "won",
    "fair_won",
    "cost",
    "fair_probability",
    "fair_books",
    "fair_basis",
    "fair_as_of",
    "cannot_price",
)

_HUNDRED = Fraction(RISKED)
#: The longest price, and fair price, restated: the calculators' bound
#: (``odds.bounded_price``). With ``d`` and ``1/p`` at most this, every amount is finite.
MAX_PRICE = Fraction(MAX_DECIMAL_ODDS)


def cents(amount: Fraction) -> float:
    """``amount`` rounded once to the cent, half up (a tie away from zero), as a float
    (``-0.00`` is ``0.0``)."""
    whole = math.floor(abs(amount) * 100 + Fraction(1, 2))
    if whole == 0:
        return 0.0
    signed = -whole if amount < 0 else whole
    return float(Decimal(signed).scaleb(-2))


def american(price: int) -> Fraction:
    """The exact decimal odds of a whole American price (at least 100 in size)."""
    value = Fraction(price)
    return 1 + value / 100 if value > 0 else 1 + 100 / -value


def printed(probability: float) -> Fraction:
    """A probability exactly as JSON prints it (the shortest text of the float)."""
    return Fraction(repr(probability))


def _fair(
    p: float | None,
    basis: str | None,
    books: int | None,
    as_of: str | None,
    reason: str | None,
    d: Fraction | None,
    fair_only: bool,
    exact: Fraction | None = None,
) -> dict[str, Any]:
    """The restatement. ``p`` is the fair probability as printed (``fair_probability``);
    ``exact`` its exact value, when the screen has one finer than the print (by default
    the printed figure itself)."""
    out: dict[str, Any] = dict.fromkeys(KEYS)
    out["risked"] = float(RISKED)
    out.update(fair_books=books, fair_basis=basis, fair_as_of=as_of)
    if exact is None and p is not None and math.isfinite(p):
        exact = printed(p)
    if not fair_only and (d is None or d <= 1 or d > MAX_PRICE):
        out["cannot_price"] = "price_out_of_range"
        return out
    if reason is None and (exact is None or not 0 < exact < 1 or exact * MAX_PRICE < 1):
        reason = "probability_out_of_range" if exact is not None or p is not None else None
    if reason is not None:
        out["cannot_price"] = reason
        if not fair_only:
            assert d is not None
            out["won"] = cents(_HUNDRED * (d - 1))
        return out
    if exact is None:
        raise ValueError("a restatement without a reason needs a fair probability")
    price = 1 / exact if fair_only else d
    assert price is not None
    out["won"] = cents(_HUNDRED * (price - 1))
    out["fair_won"] = cents(_HUNDRED * (1 / exact - 1))
    out["cost"] = 0.0 if fair_only else cents(_HUNDRED * (1 - exact * price))
    out["fair_probability"] = p
    return out


def restate(
    d: Fraction | None,
    p: float | None = None,
    *,
    basis: str | None = None,
    books: int | None = None,
    as_of: str | None = None,
    reason: str | None = None,
    exact: Fraction | None = None,
) -> dict[str, Any]:
    """One price with exact decimal odds ``d`` restated per $100 against the fair
    probability: ``exact`` when given, else ``p`` exactly as printed. ``p`` is what
    ``fair_probability`` prints. ``reason`` names why no cost is priced."""
    return _fair(p, basis, books, as_of, reason, d, fair_only=False, exact=exact)


def restate_fair(
    p: float | None,
    *,
    basis: str | None,
    books: int | None = None,
    as_of: str | None = None,
    reason: str | None = None,
    exact: Fraction | None = None,
) -> dict[str, Any]:
    """The fair price itself (``d = 1/p``, ``p`` = ``exact`` when given) restated: ``won``
    equals ``fair_won`` and the cost is 0 by definition. Without a priced ``p``, ``won`` is
    null too."""
    return _fair(p, basis, books, as_of, reason, None, fair_only=True, exact=exact)


# ------------------------------------------------------------ entered prices
def entered(value: Any, odds_format: str) -> Fraction:
    """A price as a calculator reads it (the same checks and errors as
    ``calculators._price``), as exact decimal odds."""
    calc._price(value, odds_format)
    if odds_format == "american":
        if isinstance(value, str):
            text = value.strip()
            return american(int(Decimal(text[1:] if text.startswith("+") else text)))
        return american(int(value))
    if odds_format == "decimal":
        return Fraction(calc._price(value, odds_format))
    text = str(value).strip()
    match = _FRACTION_RE.match(text)
    if match:
        return 1 + Fraction(Decimal(match.group(1))) / Fraction(Decimal(match.group(2)))
    return 1 + Fraction(Decimal(text))


def stored(price: str) -> Fraction:
    """A stored tracker price as it is shown (``shown_odds``), exactly."""
    return Fraction(shown_odds(Decimal(price)))


# ------------------------------------------------------------- the board
def _against_consensus(
    price: int, probability: float | None, books: int, now: str, compared: bool
) -> dict[str, Any]:
    d = american(price)
    common: dict[str, Any] = {"basis": "consensus", "books": books, "as_of": now}
    if books < MIN_CONSENSUS_BOOKS:
        return restate(d, reason="thin_consensus", **common)
    if not compared or probability is None:
        return restate(d, reason="not_compared", **common)
    return restate(d, probability, **common)


def _consensus(
    quotes: Sequence[Quote], clock: Clock, market: str
) -> tuple[dict[str, float], list[float], int]:
    found = consensus_probability(quotes, clock, market)
    keys, probabilities = found["outcome_keys"], found["probabilities"]
    return dict(zip(keys, probabilities, strict=True)), probabilities, found["books_used"]


def _best_americans(rows: Sequence[Any]) -> dict[str, int]:
    """The American price of the best quote per outcome key, chosen exactly as
    ``market.best_of`` chooses (highest decimal price, the first book wins a tie)."""
    best: dict[str, tuple[Decimal, int]] = {}
    for row in rows:
        for (key, _line, price), decimal in zip(row.outcomes, row.prices, strict=True):
            if key not in best or decimal > best[key][0]:
                best[key] = (decimal, price)
    return {key: price for key, (_, price) in best.items()}


def best_moneyline(event: dict[str, Any], quotes: Sequence[Quote], clock: Clock) -> dict[str, Any]:
    """``dollars.best_moneyline``: the best moneyline price of each side (as
    ``odds.best_moneyline``) against the moneyline consensus of the same quotes."""
    if event["status"] == "final":
        return dict.fromkeys(("home", "away", "draw"))
    best = _best_americans(usable(rows_of(quotes, clock)))
    probabilities, _, books = _consensus(quotes, clock, "moneyline")
    return {
        side: _against_consensus(best[side], probabilities.get(side), books, clock["now"], True)
        if side in best
        else None
        for side in ("home", "away", "draw")
    }


def book_rows(quotes: Sequence[Quote], clock: Clock, market: str) -> dict[str, Any]:
    """``dollars.book_rows``: every price of every book (as ``odds.book_rows``), the
    consensus fair prices, and the best prices, against the consensus of the compared
    books. A quote outside the comparison is ``not_compared``."""
    rows = rows_of(quotes, clock)
    compared_rows = comparable(rows, market)
    compared = {row.index for row in compared_rows}
    probabilities, listed, books = _consensus(quotes, clock, market)
    now = clock["now"]
    best = _best_americans(compared_rows)
    thin = "thin_consensus" if books < MIN_CONSENSUS_BOOKS else None
    return {
        "rows": [
            [
                _against_consensus(price, probabilities.get(key), books, now, row.index in compared)
                for (key, _line, price), _decimal in zip(row.outcomes, row.prices, strict=False)
            ]
            for row in rows
        ],
        "consensus": [
            restate_fair(p, basis="consensus", books=books, as_of=now, reason=thin) for p in listed
        ],
        "best": [
            _against_consensus(price, probabilities.get(key), books, now, True)
            for key, price in best.items()
        ],
    }


def value_row(
    quotes: Sequence[Quote],
    clock: Clock,
    market: str,
    line: float | None,
    keys: str,
    outcome: str,
) -> dict[str, Any]:
    """``dollars.value_row``: the value row's best price (as ``value.best_vs_consensus``)
    against the row's own printed consensus probability of the other books. The price is
    read from the quote the row was built from (same line, same outcomes, the row's book),
    so a book quoting the market on more than one line cannot lend another line's price."""
    row = _value(quotes, clock, market, line, keys, outcome)
    group = _value_groups(quotes, clock, market).get((line, tuple(keys.split("|"))), [])
    index = keys.split("|").index(outcome)
    price = next(r.outcomes[index][2] for r in group if r.book == row["book_key"])
    return {
        "best_price": restate(
            american(price),
            row["consensus_probability"],
            basis="consensus",
            books=row["books_in_consensus"],
            as_of=clock["now"],
        )
    }


def prop_offers(offers: Sequence[Offer], clock: Clock) -> dict[str, Any]:
    """``dollars.prop_offers``: each offer's over and under (as ``prop.offer_rows``) and the
    best over and under (as ``prop.best_prices``) against the prop consensus: the mean
    multiplicative no-vig over and under probability, 6 places, of the compared offers
    (open, not stale, on the consensus line) that price both sides."""
    judged = _judged(offers, clock)
    rows = judged["rows"]
    compared = {
        i for i, r in enumerate(rows) if r[1] == "open" and not r[2] and r[3] == judged["line"]
    }
    if judged["line"] is None:
        compared = set()
    over_sum = under_sum = 0.0
    books = 0
    for i in sorted(compared):
        over, under = rows[i][4], rows[i][5]
        if over is not None and under is not None:
            fair = no_vig([over, under]).fair_probabilities
            over_sum += fair[0]
            under_sum += fair[1]
            books += 1
    p_over = round(over_sum / books, 6) if books else None
    p_under = round(under_sum / books, 6) if books else None
    now = clock["now"]

    def side(i: int, column: int, p: float | None) -> dict[str, Any] | None:
        if rows[i][column] is None:
            return None
        return _against_consensus(offers[i][column], p, books, now, i in compared)

    over_best = next((i for i, mark in enumerate(judged["over_marks"]) if mark), None)
    under_best = next((i for i, mark in enumerate(judged["under_marks"]) if mark), None)
    return {
        "over": [side(i, 4, p_over) for i in range(len(rows))],
        "under": [side(i, 5, p_under) for i in range(len(rows))],
        "best_over": side(over_best, 4, p_over) if over_best is not None else None,
        "best_under": side(under_best, 5, p_under) if under_best is not None else None,
    }


# ----------------------------------------------------------- the tracker
def bet_price(price: str) -> dict[str, Any]:
    """``dollars.bet_price``: the bet's shown price (as ``tracker.shown_price``). No cost is
    priced (``not_kept``): Dollar View does not compare a tracked bet with a placement-time
    consensus. The snapshot archive (P0.1) can give one as of ``placed_at`` for a
    structured leg captured while ``snapshot_archive`` was on; F06 does not read it (OQ-75)."""
    return {"price": restate(stored(price), reason="not_kept")}


def bet_legs(bet: dict[str, Any]) -> dict[str, Any]:
    """``dollars.bet_legs``: each leg's price and closing price as entered (as
    ``tracker.entered``); no cost is priced (``not_kept``, as ``bet_price``)."""
    legs = bet["legs"]
    return {
        "legs": [restate(stored(leg[1]), reason="not_kept") for leg in legs],
        "closing_legs": [
            restate(stored(leg[2]), reason="not_kept") if leg[2] is not None else None
            for leg in legs
        ],
    }


# ------------------------------------------------------- the calculators
def calc_convert(request: dict[str, Any]) -> dict[str, Any]:
    """``dollars.calc_convert``: the price typed; there is no fair price to compare."""
    calc.convert(request)
    return {
        "price": restate(entered(request["odds"], request["odds_format"]), reason="no_fair_price")
    }


def calc_no_vig(request: dict[str, Any]) -> dict[str, Any]:
    """``dollars.calc_no_vig``: each fair price the calculator shows, restated from the
    exact decimal it is built from (``probability_to_decimal`` of the unrounded no-vig
    probability), and each price typed against that fair price. ``fair_probability`` is
    the printed no-vig probability."""
    out = calc.no_vig(request)
    fmt = request["odds_format"]
    shown = out["outcomes[*].no_vig_probability"]
    decimals = [calc._price(value, fmt) for value in request["odds"]]
    exact = [
        1 / Fraction(probability_to_decimal(fair)) for fair in no_vig(decimals).fair_probabilities
    ]
    return {
        "prices": [
            restate(entered(value, fmt), p, basis="entered_prices", exact=q)
            for value, p, q in zip(request["odds"], shown, exact, strict=True)
        ],
        "fair_prices": [
            restate_fair(p, basis="entered_prices", exact=q)
            for p, q in zip(shown, exact, strict=True)
        ],
    }


def calc_ev(request: dict[str, Any]) -> dict[str, Any]:
    """``dollars.calc_ev``: the price typed against the win probability the user entered."""
    out = calc.ev(request)
    d = entered(request["odds"], request["odds_format"])
    return {"price": restate(d, out["win_probability"], basis="entered_probability")}


def calc_parlay(request: dict[str, Any]) -> dict[str, Any]:
    """``dollars.calc_parlay``: each leg against its entered win probability (no fair price
    without one), and the combined price of the counted legs (their exact product)
    against the combined probability, when the calculator computes one, as the exact
    product of the probabilities entered for the counted legs (``fair_probability`` is
    the printed combined probability, 6 places)."""
    out = calc.parlay(request)
    legs = request["legs"]
    prices = [entered(leg["odds"], leg["odds_format"]) for leg in legs]
    restated = []
    for leg, d in zip(legs, prices, strict=True):
        p = leg.get("win_probability")
        restated.append(
            restate(d, p, basis="entered_probability")
            if p is not None
            else restate(d, reason="no_fair_price")
        )
    combined: dict[str, Any] | None = None
    if out["combined_price"] is not None:
        product = Fraction(1)
        joint = Fraction(1)
        for leg, d in zip(legs, prices, strict=True):
            if leg["result"] not in ("push", "void"):
                product *= d
                if leg.get("win_probability") is not None:
                    joint *= printed(leg["win_probability"])
        p = out["combined_probability"]
        combined = (
            restate(product, p, basis="entered_probability", exact=joint)
            if p is not None
            else restate(product, reason="no_fair_price")
        )
    return {"legs": restated, "combined": combined}


def calc_clv(request: dict[str, Any]) -> dict[str, Any]:
    """``dollars.calc_clv``: the price taken and the closing price against the no-vig
    closing probability, unrounded as the calculator computes it (``fair_probability`` is
    the printed figure); no fair price without the other side's closing price."""
    out = calc.clv(request)
    fmt = request["odds_format"]
    p = out["closing_no_vig_probability"]
    exact: Fraction | None = None
    if p is not None:
        fair = closing_line_value(
            calc._price(request["odds"], fmt),
            calc._price(request["closing_odds"], fmt, "The closing price"),
            calc._price(request["closing_opposite_odds"], fmt, "The closing opposite price"),
        ).closing_no_vig_probability
        assert fair is not None
        exact = printed(fair)

    def one(value: Any) -> dict[str, Any]:
        d = entered(value, fmt)
        if p is None:
            return restate(d, reason="no_fair_price")
        return restate(d, p, basis="entered_prices", exact=exact)

    return {"price": one(request["odds"]), "closing_price": one(request["closing_odds"])}
