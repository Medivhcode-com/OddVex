"""The five calculators, from the request body to every number and line of working they
show (moved from ``api/quant_routes.py``).

Each function takes the validated request as plain JSON data (``request``), exactly as
calculation provenance records it (P0.2), and returns every output under the path the
response shows it at (``outcomes[*].price``), plus the worked ``steps`` text. Prices are
parsed here, so the request alone reproduces every number. Pure: no clock, no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .clv import closing_line_value
from .errors import QuantError
from .ev import expected_value
from .novig import no_vig as _no_vig
from .odds import (
    MAX_DECIMAL_ODDS,
    bounded_price,
    decimal_to_american,
    parse_odds,
    price_formats,
    probability_to_decimal,
)
from .parlay import ParlayLeg, combine_parlay


def user_odds(value: float | int | str, odds_format: str) -> Decimal:
    """A user-supplied price in decimal odds (raises ``QuantError``). A leading ``+`` is
    allowed on American and decimal text; a whole American number may be sent as a float."""
    if isinstance(value, str):
        text = value.strip()
        if odds_format != "fractional" and text.startswith("+"):
            text = text[1:]
        return parse_odds(odds_format, text)  # type: ignore[arg-type]
    if odds_format == "american" and float(value).is_integer():
        return parse_odds(odds_format, int(value))
    return parse_odds(odds_format, value)  # type: ignore[arg-type]


def _price(value: Any, odds_format: str, what: str = "The price") -> Decimal:
    """A price as typed, in decimal odds: ``QuantError`` for one that is not a price in
    ``odds_format`` or is longer than :data:`MAX_DECIMAL_ODDS`."""
    try:
        decimal = user_odds(value, odds_format)
    except ArithmeticError as exc:
        # A number with an exponent too large for decimal arithmetic, such as "1e9999999".
        raise QuantError(
            f"{what} is too long to compute: in decimal odds it must be at most {MAX_DECIMAL_ODDS}",
            code="odds_out_of_range",
        ) from exc
    return bounded_price(decimal, what)


def _fmt(value: Decimal | float, places: int = 4) -> str:
    return f"{float(value):.{places}f}"


def _pct(value: float, places: int = 2) -> str:
    return f"{value * 100:.{places}f}%"


def _american(value: int) -> str:
    return f"+{value}" if value > 0 else str(value)


def _conversion_step(value: Any, odds_format: str, decimal: Decimal) -> str:
    if odds_format == "american":
        american = decimal_to_american(decimal)
        if american > 0:
            return f"American {_american(american)}: decimal = 1 + {american}/100 = {_fmt(decimal)}"
        return f"American {american}: decimal = 1 + 100/{abs(american)} = {_fmt(decimal)}"
    if odds_format == "fractional":
        return f"Fractional {value}: decimal = 1 + {value} = {_fmt(decimal)}"
    return f"Decimal {_fmt(decimal)} (already decimal odds)"


def _round(value: float | None, places: int) -> float | None:
    return round(value, places) if value is not None else None


# ------------------------------------------------------------------- convert
def convert(request: dict[str, Any]) -> dict[str, Any]:
    """``calc.convert``: one price in the four notations."""
    odds_format = request["odds_format"]
    decimal = _price(request["odds"], odds_format)
    price = price_formats(decimal)
    return {
        "price": price,
        "steps": [
            _conversion_step(request["odds"], odds_format, decimal),
            f"American = {_american(int(price['american']))} (nearest whole number)",
            f"Fractional = {price['fractional']} (reduced, denominator up to 100)",
            f"Implied probability = 1 / {_fmt(decimal)} = "
            f"{_pct(float(price['implied_probability']))} (includes the bookmaker margin)",
        ],
    }


# -------------------------------------------------------------------- no-vig
def no_vig(request: dict[str, Any]) -> dict[str, Any]:
    """``calc.no_vig``: implied and multiplicative no-vig probabilities of every outcome,
    the fair prices, the overround and the hold."""
    odds_format = request["odds_format"]
    decimals = [_price(value, odds_format) for value in request["odds"]]
    labels = list(request.get("labels") or [])
    labels += [f"Outcome {i + 1}" for i in range(len(labels), len(decimals))]
    result = _no_vig(decimals)
    booksum = 1.0 + result.overround
    steps = [
        f"{label}: implied = 1 / {_fmt(decimal)} = {_pct(implied)}"
        for label, decimal, implied in zip(
            labels, decimals, result.implied_probabilities, strict=False
        )
    ]
    steps.append(
        "Sum of implied probabilities = "
        + " + ".join(_pct(p) for p in result.implied_probabilities)
        + f" = {_pct(booksum)}"
    )
    steps.append(f"Overround = {_pct(booksum)} - 100% = {_pct(result.overround)}")
    steps.append(f"Hold = 1 - 1/{booksum:.4f} = {_pct(result.hold)}")
    steps += [
        f"{label}: no-vig = {_pct(implied)} / {_pct(booksum)} = {_pct(fair)}"
        for label, implied, fair in zip(
            labels, result.implied_probabilities, result.fair_probabilities, strict=False
        )
    ]
    rows = list(
        zip(labels, decimals, result.implied_probabilities, result.fair_probabilities, strict=False)
    )
    return {
        "outcomes[*].label": [label for label, _, _, _ in rows],
        "outcomes[*].price": [price_formats(decimal) for _, decimal, _, _ in rows],
        "outcomes[*].implied_probability": [round(implied, 6) for _, _, implied, _ in rows],
        "outcomes[*].no_vig_probability": [round(fair, 6) for _, _, _, fair in rows],
        "outcomes[*].fair_price": [
            price_formats(probability_to_decimal(fair)) for _, _, _, fair in rows
        ],
        "overround": round(result.overround, 6),
        "hold": round(result.hold, 6),
        "steps": steps,
    }


# ------------------------------------------------------------------------ EV
def ev(request: dict[str, Any]) -> dict[str, Any]:
    """``calc.ev``: expected value of a price for the win probability the user entered."""
    odds_format = request["odds_format"]
    decimal = _price(request["odds"], odds_format)
    stake = request["stake"]
    result = expected_value(request["win_probability"], decimal, stake)
    p = result.win_probability
    return {
        "price": price_formats(decimal),
        "win_probability": p,
        "stake": stake,
        "ev_per_unit": round(result.ev_per_unit, 6),
        "ev_percent": round(result.ev_percent, 4),
        "expected_profit": float(result.expected_profit),
        "breakeven_probability": round(result.breakeven_probability, 6),
        "edge": round(result.edge, 6),
        "steps": [
            _conversion_step(request["odds"], odds_format, decimal),
            f"Profit per unit if it wins = {_fmt(decimal)} - 1 = {_fmt(decimal - 1)}",
            f"EV per unit = p x profit - (1 - p) = {p:.4f} x {_fmt(decimal - 1)} - {1 - p:.4f} "
            f"= {result.ev_per_unit:+.4f}",
            f"EV% = {result.ev_percent:+.2f}%",
            f"Break-even probability = 1 / {_fmt(decimal)} = {_pct(result.breakeven_probability)}",
            f"Expected profit on a {stake:.2f} stake = {float(result.expected_profit):+.2f}",
        ],
    }


# -------------------------------------------------------------------- parlay
def _dropped(leg: dict[str, Any]) -> bool:
    return leg["result"] in ("push", "void")


def parlay(request: dict[str, Any]) -> dict[str, Any]:
    """``calc.parlay``: combined price of the counted legs (pushed and void legs count as
    1), payout and profit for a stake, and the combined probability when every active leg
    has one and the legs are from distinct known events (assumes independence)."""
    legs: Sequence[dict[str, Any]] = request["legs"]
    stake = request.get("stake")
    decimals = [_price(leg["odds"], leg["odds_format"]) for leg in legs]
    labels = [leg.get("label") or f"Leg {i + 1}" for i, leg in enumerate(legs)]
    combined = Decimal(1)
    for leg, decimal in zip(legs, decimals, strict=True):
        if not _dropped(leg):
            combined *= decimal
    bounded_price(combined, "The combined price of the parlay")
    result = combine_parlay(
        [
            ParlayLeg(
                decimal_odds=decimal,
                event_id=leg.get("event_id"),
                win_probability=leg.get("win_probability"),
                result=leg["result"],
                label=label,
            )
            for leg, decimal, label in zip(legs, decimals, labels, strict=True)
        ],
        stake=stake,
    )
    steps: list[str] = []
    factors: list[str] = []
    for leg, decimal, label in zip(legs, decimals, labels, strict=True):
        if _dropped(leg):
            steps.append(f"{label}: {leg['result']}, dropped (counts as 1.0000)")
        else:
            steps.append(f"{label}: decimal {_fmt(decimal)}")
            factors.append(_fmt(decimal))
    steps.append(
        "Combined decimal = "
        + (" x ".join(factors) if factors else "1.0000 (no active legs)")
        + f" = {_fmt(result.combined_decimal)}"
    )
    if stake is not None and result.payout is not None and result.profit is not None:
        steps.append(
            f"Payout = {stake:.2f} x {_fmt(result.combined_decimal)} = "
            f"{float(result.payout):.2f} (profit {float(result.profit):+.2f})"
        )
    if result.combined_probability is not None:
        steps.append(
            "Combined probability = "
            + " x ".join(
                f"{leg['win_probability']:.4f}"
                for leg in legs
                if leg.get("win_probability") is not None and not _dropped(leg)
            )
            + f" = {_pct(result.combined_probability)} (assumes independence)"
        )
    # Without a combined probability the working ends here: the reason is in
    # ``probability_status`` and ``probability_note``, not in a step that computes nothing.
    return {
        "legs[*].label": labels,
        "legs[*].counted": [not _dropped(leg) for leg in legs],
        "legs[*].price": [price_formats(decimal) for decimal in decimals],
        "combined_price": (
            price_formats(result.combined_decimal) if result.combined_decimal > 1 else None
        ),
        "combined_decimal": round(float(result.combined_decimal), 4),
        "active_legs": result.active_legs,
        "dropped_legs": result.dropped_legs,
        "stake": stake,
        "payout": float(result.payout) if result.payout is not None else None,
        "profit": float(result.profit) if result.profit is not None else None,
        "combined_probability": _round(result.combined_probability, 6),
        "probability_status": result.probability_status,
        "probability_note": result.probability_note,
        "correlation_warnings": list(result.correlation_warnings),
        "steps": steps,
    }


# ----------------------------------------------------------------------- CLV
def clv(request: dict[str, Any]) -> dict[str, Any]:
    """``calc.clv``: closing line value of a price, and with the other side's closing
    price the no-vig closing probability, the probability delta and the EV at the close."""
    odds_format = request["odds_format"]
    taken = _price(request["odds"], odds_format)
    closing = _price(request["closing_odds"], odds_format, "The closing price")
    opposite = (
        _price(request["closing_opposite_odds"], odds_format, "The closing opposite price")
        if request.get("closing_opposite_odds") is not None
        else None
    )
    result = closing_line_value(taken, closing, opposite)
    steps = [
        f"Price taken: decimal {_fmt(taken)}",
        f"Closing price: decimal {_fmt(closing)}",
        f"CLV = {_fmt(taken)} / {_fmt(closing)} - 1 = {result.clv_percent:+.2f}%",
    ]
    if result.closing_no_vig_probability is not None and opposite is not None:
        implied_taken = float(1 / taken)
        steps += [
            f"No-vig closing probability from {_fmt(closing)} and {_fmt(opposite)} = "
            f"{_pct(result.closing_no_vig_probability)}",
            f"Implied probability of the price taken = 1 / {_fmt(taken)} = {_pct(implied_taken)}",
            f"Probability delta = {_pct(result.closing_no_vig_probability)} - "
            f"{_pct(implied_taken)} = {(result.no_vig_probability_delta or 0) * 100:+.2f} points",
        ]
    else:
        steps.append("No-vig comparison skipped: closing price of the other side not supplied")
    return {
        "price": price_formats(taken),
        "closing_price": price_formats(closing),
        "clv": round(result.clv_percent / 100, 6),
        "clv_percent": round(result.clv_percent, 4),
        "beat_close": result.beat_close,
        "closing_no_vig_probability": _round(result.closing_no_vig_probability, 6),
        "no_vig_probability_delta": _round(result.no_vig_probability_delta, 6),
        "ev_at_close_percent": _round(result.ev_at_close_percent, 4),
        "steps": steps,
    }


CONVERT_OUTPUTS = ("price", "steps")
NO_VIG_OUTPUTS = (
    "outcomes[*].label",
    "outcomes[*].price",
    "outcomes[*].implied_probability",
    "outcomes[*].no_vig_probability",
    "outcomes[*].fair_price",
    "overround",
    "hold",
    "steps",
)
EV_OUTPUTS = (
    "price",
    "win_probability",
    "stake",
    "ev_per_unit",
    "ev_percent",
    "expected_profit",
    "breakeven_probability",
    "edge",
    "steps",
)
PARLAY_OUTPUTS = (
    "legs[*].label",
    "legs[*].counted",
    "legs[*].price",
    "combined_price",
    "combined_decimal",
    "active_legs",
    "dropped_legs",
    "stake",
    "payout",
    "profit",
    "combined_probability",
    "probability_status",
    "probability_note",
    "correlation_warnings",
    "steps",
)
CLV_OUTPUTS = (
    "price",
    "closing_price",
    "clv",
    "clv_percent",
    "beat_close",
    "closing_no_vig_probability",
    "no_vig_probability_delta",
    "ev_at_close_percent",
    "steps",
)
