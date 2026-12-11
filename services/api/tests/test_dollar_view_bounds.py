"""F06 Dollar View: every restatement is finite, or says why it is not priced.

Review round 2 found that a win probability the API accepts (any value in (0, 1)) could
make ``fair_won`` infinite: ``100 x (1/p - 1)`` for ``p = 1e-310`` is above the largest
float, so the JSON printed ``null`` with no ``cannot_price`` (breaking the rule that an
amount is null only when a reason is given), and with ``provenance=true`` the answer was a
500. The rule since then (``quant/dollars.py``): a price longer than
``quant.odds.MAX_DECIMAL_ODDS`` (the bound every calculator price already has) is
``price_out_of_range``, and a fair probability whose fair price ``1/p`` is longer than it is
``probability_out_of_range``. Inside those bounds every amount is at most about $10^12, so
always finite.
"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from oddvex_api.flags.service import set_flag
from oddvex_api.quant import dollars
from oddvex_api.quant.odds import MAX_DECIMAL_ODDS

AMOUNTS = ("won", "fair_won", "cost", "fair_probability")


@pytest.fixture
def on(client: TestClient) -> TestClient:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        for key in ("dollar_view", "calculation_provenance"):
            set_flag(db, key, True)
        db.commit()
    return client


def _whole(restated: dict[str, Any]) -> None:
    """The DollarsOut contract: every amount is a finite number, or ``cannot_price`` says
    why the fair-price amounts are null (``won`` too for ``price_out_of_range``)."""
    for key in AMOUNTS:
        value = restated[key]
        assert value is None or math.isfinite(value), (key, restated)
    if restated["cannot_price"] is None:
        assert all(restated[key] is not None for key in AMOUNTS), restated
    else:
        assert restated["fair_won"] is None and restated["cost"] is None, restated
        assert restated["fair_probability"] is None, restated


TINY_EV = [1e-310, 1e-30, 1e-11]
TINY_PARLAY = [[1e-200, 1e-200], [1e-6, 1e-6]]


@pytest.mark.parametrize("probability", TINY_EV)
@pytest.mark.parametrize("query", ["dollar_view=true", "dollar_view=true&provenance=true"])
def test_an_ev_request_with_a_tiny_probability_answers_whole(
    on: TestClient, probability: float, query: str
) -> None:
    body = {"odds": 150, "win_probability": probability, "stake": 100}
    response = on.post(f"/v1/quant/ev?{query}", json=body)
    assert response.status_code == 200, response.text
    restated = response.json()["dollars"]
    _whole(restated)
    assert restated["won"] == 150.0
    assert restated["cannot_price"] == "probability_out_of_range"


@pytest.mark.parametrize("probabilities", TINY_PARLAY)
@pytest.mark.parametrize("query", ["dollar_view=true", "dollar_view=true&provenance=true"])
def test_a_parlay_with_tiny_probabilities_answers_whole(
    on: TestClient, probabilities: list[float], query: str
) -> None:
    legs = [
        {"odds": 150, "event_id": f"e{i}", "win_probability": p}
        for i, p in enumerate(probabilities)
    ]
    response = on.post(f"/v1/quant/parlay?{query}", json={"legs": legs})
    assert response.status_code == 200, response.text
    combined = response.json()["combined_price_dollars"]
    _whole(combined)
    assert combined["won"] == 525.0
    assert combined["cannot_price"] == "probability_out_of_range"
    for leg in response.json()["legs"]:
        _whole(leg["dollars"])


def test_the_bound_is_the_calculators_price_bound() -> None:
    bound = Fraction(MAX_DECIMAL_ODDS)
    at = 1 / bound
    # Exactly at the bound the fair price is MAX_DECIMAL_ODDS itself: priced, and finite.
    priced = dollars.restate(Fraction(2), 1e-10, basis="entered_probability", exact=at)
    _whole(priced)
    assert priced["cannot_price"] is None
    assert priced["fair_won"] == dollars.cents(100 * (bound - 1))
    # A hair below it, the fair price is longer than any calculator price may be.
    below = dollars.restate(
        Fraction(2), 1e-10, basis="entered_probability", exact=at * Fraction(999, 1000)
    )
    assert below["cannot_price"] == "probability_out_of_range"
    _whole(below)
    # The same for the fair price restated alone, and for a price longer than the bound.
    alone = dollars.restate_fair(1e-300, basis="entered_probability")
    assert alone["cannot_price"] == "probability_out_of_range" and alone["won"] is None
    long = dollars.restate(bound + 1, 0.5, basis="entered_probability")
    assert long["cannot_price"] == "price_out_of_range" and long["won"] is None


_PROBABILITY = st.one_of(
    st.floats(min_value=5e-324, max_value=1.0, exclude_max=True, allow_subnormal=True),
    st.sampled_from([5e-324, 1e-310, 1e-200, 1e-30, 1e-11, 1e-10, 0.999999999999]),
)
_PRICE = st.one_of(
    st.fractions(min_value=Fraction(1), max_value=Fraction(10**12)),
    st.sampled_from(
        [Fraction(MAX_DECIMAL_ODDS), Fraction(MAX_DECIMAL_ODDS) + 1, Fraction(10**400)]
    ),
)


@settings(max_examples=300, deadline=None, derandomize=True)
@given(_PRICE, _PROBABILITY)
def test_every_restatement_is_finite_or_gives_a_reason(price: Fraction, p: float) -> None:
    _whole(dollars.restate(price, p, basis="entered_probability"))
    _whole(dollars.restate_fair(p, basis="entered_probability"))
