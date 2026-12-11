"""F06 Dollar View: a restatement agrees with the price it sits beside.

Review round 1 found the no-vig calculator's ``fair_price_dollars`` restating a price up to
$37 per $100 away from the fair price printed above it: the dollars were computed from the
no-vig probability rounded to 6 places, the fair price from the unrounded one. The rule
since then (``quant/dollars.py``): every amount comes from the exact, unrounded value the
screen works with, and is rounded once; a printed figure is only a label. These tests hold
the calculators and the value row to it, at the level of the methods, independently of
``quant`` where they compute an expected value.
"""

from __future__ import annotations

from fractions import Fraction
from math import floor
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from oddvex_api.quant import calculators as calc
from oddvex_api.quant import dollars

from .provenance_curated import FRESH, UP


def _cents(amount: Fraction) -> float:
    whole = floor(abs(amount) * 100 + Fraction(1, 2))
    return float(Fraction(-whole if amount < 0 else whole, 100)) if whole else 0.0


def _near(amount: float | None, exact: Fraction) -> bool:
    """``amount`` is ``exact`` to the cent (within half a cent, plus binary noise)."""
    assert amount is not None
    return abs(Fraction(repr(amount)) - exact) <= Fraction(1, 200) + Fraction(1, 10**9)


def _beside(won: float | None, shown: dict[str, Any]) -> bool:
    """``won`` restates the printed price ``shown`` (decimal at 4 places): within the half
    cent of its own rounding and the half cent of the 4-place decimal."""
    assert won is not None
    beside = 100 * (Fraction(repr(shown["decimal"])) - 1)
    return abs(Fraction(repr(won)) - beside) <= Fraction(101, 10000)


def _no_vig(odds: list[Any], fmt: str = "american") -> dict[str, Any]:
    return {"odds": odds, "odds_format": fmt, "labels": None}


# ------------------------------------------------------------- the no-vig calculator
def test_the_reported_long_shots_restate_the_fair_price_shown() -> None:
    for request, won in (
        (_no_vig(["+88736", "-100000"]), 88747.25),
        (_no_vig(["900", "1.001"], "decimal"), 89910.09),
    ):
        shown = calc.no_vig(request)["outcomes[*].fair_price"][0]
        fair = dollars.calc_no_vig(request)["fair_prices"][0]
        assert (fair["won"], fair["fair_won"], fair["cost"]) == (won, won, 0.0)
        assert _beside(fair["won"], shown), (fair["won"], shown)
    # The printed probability stays the label.
    fair = dollars.calc_no_vig(_no_vig(["+88736", "-100000"]))["fair_prices"][0]
    assert fair["fair_probability"] == 0.001126


_AMERICAN = st.one_of(
    st.integers(min_value=100, max_value=200_000),
    st.integers(min_value=-200_000, max_value=-100),
)


@settings(max_examples=150, deadline=None, derandomize=True)
@given(st.lists(_AMERICAN, min_size=2, max_size=4))
def test_every_fair_price_and_price_of_the_no_vig_calculator_is_restated_exactly(
    odds: list[int],
) -> None:
    request = _no_vig(odds)
    out = calc.no_vig(request)
    restated = dollars.calc_no_vig(request)
    implied = [1 / dollars.american(a) for a in odds]
    for i, a in enumerate(odds):
        q = implied[i] / sum(implied)
        fair = restated["fair_prices"][i]
        assert _beside(fair["won"], out["outcomes[*].fair_price"][i])
        assert _near(fair["won"], 100 * (1 / q - 1))
        price = restated["prices"][i]
        assert price["won"] == _cents(100 * (dollars.american(a) - 1))
        # The price's fair_won is the fair price beside it, and its cost is against it.
        assert price["fair_won"] == fair["won"]
        assert _near(price["cost"], 100 * (1 - q * dollars.american(a)))
        assert price["fair_probability"] == out["outcomes[*].no_vig_probability"][i]


# ------------------------------------------------------------------- the parlay
def test_a_parlay_is_priced_against_the_probabilities_entered_not_the_printed_product() -> None:
    legs = [
        {
            "odds": 400,
            "odds_format": "american",
            "event_id": f"e{i}",
            "win_probability": 0.15,
            "result": "pending",
        }
        for i in range(4)
    ]
    request = {"legs": legs, "stake": None}
    assert calc.parlay(request)["combined_probability"] == 0.000506
    combined = dollars.calc_parlay(request)["combined"]
    # 0.15**4 = 0.00050625 exactly; 625 x 0.00050625 = 0.31640625; cost 68.359375 -> 68.36.
    assert combined["cost"] == 68.36
    assert combined["fair_won"] == _cents(100 * (1 / Fraction(50625, 10**8) - 1)) == 197430.86
    assert combined["fair_probability"] == 0.000506


def test_a_parlay_whose_combined_probability_prints_as_zero_is_still_priced_exactly() -> None:
    legs = [
        {
            "odds": 400,
            "odds_format": "american",
            "event_id": f"e{i}",
            "win_probability": 0.2,
            "result": "pending",
        }
        for i in range(10)
    ]
    combined = dollars.calc_parlay({"legs": legs, "stake": None})["combined"]
    assert combined["cannot_price"] is None
    assert (combined["won"], combined["fair_won"], combined["cost"]) == (
        976562400.0,
        976562400.0,
        0.0,
    )
    assert combined["fair_probability"] == 0.0


# ---------------------------------------------------------------------- the CLV
def test_clv_is_priced_against_the_unrounded_no_vig_closing_probability() -> None:
    request = {
        "odds": 1000,
        "closing_odds": 900,
        "closing_opposite_odds": 1.001,
        "odds_format": "decimal",
    }
    q = Fraction(1, 900) / (Fraction(1, 900) + 1 / Fraction("1.001"))
    out = dollars.calc_clv(request)
    for member, d in (("price", Fraction(1000)), ("closing_price", Fraction(900))):
        assert _near(out[member]["fair_won"], 100 * (1 / q - 1)), out[member]
        assert _near(out[member]["cost"], 100 * (1 - q * d)), out[member]
    assert out["price"]["fair_probability"] == calc.clv(request)["closing_no_vig_probability"]


# ----------------------------------------------------------------- the value row
def test_the_value_row_restates_the_price_of_its_own_line() -> None:
    """A book quoting the market on two lines lends neither line's price to the other."""

    def two(book: str, line: float, home: int, away: int) -> list[Any]:
        return [book, "open", FRESH, [["home", line, home], ["away", -line, away]]]

    quotes = [
        two("a", -3.5, -150, 120),  # book a's other line, listed first
        two("a", -4.5, 130, -150),
        two("b", -4.5, -110, -110),
        two("c", -4.5, -105, -105),
    ]
    row = dollars.value_row(quotes, UP, "spread", -4.5, "home|away", "home")["best_price"]
    assert row["won"] == 130.0
    assert row["fair_probability"] == 0.5
