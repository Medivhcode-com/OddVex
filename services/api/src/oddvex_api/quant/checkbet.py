"""Check My Bet (F01): the fair price of one bet slip leg, the best price overall and at the
user's books, the cost of the offered price per $100, and the combined price of a parlay
whose legs are all in different games.

Inputs use the plain shapes of :mod:`.market` (``quotes`` and ``clock``). ``books`` is a
list of sportsbook ids (``[]`` when the user's books are not known). Every price is
American odds as written on the slip (``offered``) or as quoted. Pure: no clock, no I/O.
A leg of ``check.slip`` priced from the snapshot archive also carries ``captured_at``, the
time its quotes were captured (ISO 8601, as the API writes it).

The fair probability of a leg is the mean multiplicative no-vig probability of the
outcome over every open, non-stale, fully priced book that quotes the leg's exact line,
when at least :data:`FAIR_MIN_BOOKS` do; otherwise the leg cannot be priced and the reason
says why. It is a consensus estimate of the market, not a prediction.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from .market import Clock, Quote, Row, best_of, rows_of, usable
from .novig import no_vig
from .odds import MAX_DECIMAL_ODDS, american_to_decimal, price_formats

#: The fewest books a fair price is worked out from.
FAIR_MIN_BOOKS = 3

LEG_OUTPUTS = (
    "status",
    "reason",
    "outcome_key",
    "line",
    "offered",
    "fair_probability",
    "fair_price",
    "books_used",
    "best_price",
    "best_book_key",
    "best_line",
    "your_best_price",
    "your_best_book_key",
    "your_best_line",
    "your_books_reason",
    "cost_per_100",
    "cost_reason",
    "stale_after_seconds",
)

SLIP_OUTPUTS = (
    "status",
    "reason",
    "legs_counted",
    "fair_probability",
    "fair_price",
    "min_books_used",
    "as_of",
    "offered",
    "offered_source",
    "cost_per_100",
    "cost_reason",
)

_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)
_ONE = Decimal(1)


def _offered(american: int | None) -> dict[str, Any] | None:
    return None if american is None else price_formats(american_to_decimal(american))


def _cost(offered_decimal: Decimal, fair_probability: float) -> float:
    """What the offered price gives up per $100 staked if the fair probability were true:
    ``100 x (1 - offered decimal x fair probability)``, to the cent (half to even)."""
    cost = _HUNDRED * (_ONE - offered_decimal * Decimal(str(fair_probability)))
    return float(cost.quantize(_CENT, rounding=ROUND_HALF_EVEN))


def _blank(
    status: str, reason: str | None, outcome_key: str | None, line: float | None, offered: Any
) -> dict[str, Any]:
    out: dict[str, Any] = dict.fromkeys(LEG_OUTPUTS)
    out.update(status=status, reason=reason, outcome_key=outcome_key, line=line, offered=offered)
    return out


def _on_line(row: Row, market: str, outcome_key: str, line: float | None) -> bool:
    return any(
        k == outcome_key and (market == "moneyline" or ln == line) for k, ln, _ in row.outcomes
    )


def _leg(
    quotes: Sequence[Quote],
    clock: Clock,
    books: Sequence[str],
    market: str,
    outcome_key: str,
    line: float | None,
    offered: int | None,
) -> tuple[dict[str, Any], float | None]:
    """The outputs of ``check.leg`` and the leg's fair probability (or ``None``)."""
    shown = _offered(offered)
    rows = rows_of(quotes, clock)
    found = usable(rows)
    on_line = [r for r in found if _on_line(r, market, outcome_key, line)]
    if not on_line:
        stale_only = any(
            r.status == "open"
            and r.stale
            and len(r.prices) >= 2
            and _on_line(r, market, outcome_key, line)
            for r in rows
        )
        if stale_only:
            reason = "stale_quotes"
        elif found:
            reason = "line_not_offered"
        else:
            reason = "no_usable_quote"
        return _blank("cannot_price", reason, outcome_key, line, shown), None
    if len({tuple(o[0] for o in r.outcomes) for r in on_line}) != 1:
        return _blank("cannot_price", "inconsistent_market", outcome_key, line, shown), None
    if len(on_line) < FAIR_MIN_BOOKS:
        return _blank("cannot_price", "too_few_books", outcome_key, line, shown), None
    index = [o[0] for o in on_line[0].outcomes].index(outcome_key)
    total = 0.0
    for row in on_line:
        total += no_vig(row.prices).fair_probabilities[index]
    fair_probability = round(total / len(on_line), 6)
    if not 0.0 < fair_probability < 1.0:
        return _blank("cannot_price", "out_of_range", outcome_key, line, shown), None
    out = _blank("priced", None, outcome_key, line, shown)
    best_price, best_book, best_line = best_of(on_line)[outcome_key]
    out.update(
        fair_probability=fair_probability,
        fair_price=price_formats(_ONE / Decimal(str(fair_probability))),
        books_used=len(on_line),
        best_price=price_formats(best_price),
        best_book_key=best_book,
        best_line=best_line,
        stale_after_seconds=clock["stale_after_seconds"],
    )
    yours = best_of([r for r in on_line if r.book in books]).get(outcome_key)
    if yours is not None:
        out.update(
            your_best_price=price_formats(yours[0]),
            your_best_book_key=yours[1],
            your_best_line=yours[2],
        )
    else:
        out["your_books_reason"] = "none_at_your_books" if books else "books_unknown"
    if offered is None:
        out["cost_reason"] = "no_offered_price"
    else:
        out["cost_per_100"] = _cost(american_to_decimal(offered), fair_probability)
    return out, fair_probability


def check_leg(
    quotes: Sequence[Quote],
    clock: Clock,
    books: Sequence[str],
    market: str,
    outcome_key: str,
    line: float | None,
    offered: int | None,
) -> dict[str, Any]:
    """``check.leg``: one matched leg priced against the quotes of its market."""
    return _leg(quotes, clock, books, market, outcome_key, line, offered)[0]


def check_unpriced_leg(
    offered: int | None, outcome_key: str | None, line: float | None
) -> dict[str, Any]:
    """``check.unpriced_leg``: a leg whose market was not read. Only the offered price and
    the selection are shown; the builder gives the reason."""
    return _blank("cannot_price", None, outcome_key, line, _offered(offered))


def _slip_blank(status: str | None, reason: str | None, count: int | None) -> dict[str, Any]:
    out: dict[str, Any] = dict.fromkeys(SLIP_OUTPUTS)
    out.update(status=status, reason=reason, legs_counted=count)
    return out


def _same_game(legs: Sequence[dict[str, Any]]) -> bool:
    """Whether a matched leg's game is one of the possible games of another leg."""
    for i, leg in enumerate(legs):
        event_id = leg.get("event_id")
        if event_id is None:
            continue
        for j, other in enumerate(legs):
            if i != j and event_id in other["games"]:
                return True
    return False


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def check_slip(
    legs: Sequence[dict[str, Any]],
    clock: Clock,
    offered_total: int | None,
    offered_rule: str,
    stated_legs: int | None = None,
    parlay_stated: bool = False,
) -> dict[str, Any]:
    """``check.slip``: the combined fair price and cost of a parlay of legs in different
    games. Not priced (``legs_differ``) when the legs read are not the slip it says it is:
    a header states another leg count, or the slip says it is a parlay (a parlay total or a
    parlay header) and fewer than 2 legs were read. Otherwise every output is null for a
    single leg.

    A priced combination also gives its sample size and its time, as each leg's fair price
    does: ``min_books_used``, the fewest books behind any leg's fair probability, and
    ``as_of``, the oldest of the legs' times (a leg's ``captured_at`` when it was priced
    from the archive, else its clock's ``now``), as written in the input."""
    for leg in legs:
        if "clock" in leg and leg["clock"]["now"] != clock["now"]:
            raise ValueError("every priced leg is read at the slip's instant")
    count = len(legs)
    if (stated_legs is not None and stated_legs != count) or (parlay_stated and count < 2):
        return _slip_blank("cannot_price", "legs_differ", count)
    if count < 2:
        return _slip_blank(None, None, None)
    if _same_game(legs):
        return _slip_blank("cannot_price", "same_game", count)
    probabilities: list[float] = []
    books_used: list[int] = []
    times: list[str] = []
    for leg in legs:
        if "quotes" not in leg:
            return _slip_blank("cannot_price", "leg_cannot_price", count)
        priced, probability = _leg(
            leg["quotes"],
            leg["clock"],
            leg["books"],
            leg["market"],
            leg["outcome_key"],
            leg["line"],
            leg["offered"],
        )
        if probability is None:
            return _slip_blank("cannot_price", "leg_cannot_price", count)
        probabilities.append(probability)
        books_used.append(priced["books_used"])
        times.append(leg.get("captured_at") or leg["clock"]["now"])
    product = 1.0
    for probability in probabilities:
        product *= probability
    fair_probability = round(product, 6)
    if not 0.0 < fair_probability < 1.0:
        return _slip_blank("cannot_price", "out_of_range", count)
    out = _slip_blank("priced", None, count)
    out.update(
        fair_probability=fair_probability,
        fair_price=price_formats(_ONE / Decimal(str(fair_probability))),
        min_books_used=min(books_used),
        as_of=min(times, key=_time),
        offered_source=offered_rule,
    )
    offered_decimal: Decimal | None = None
    if offered_rule == "unclear":
        out["cost_reason"] = "offered_unclear"
    elif offered_rule == "slip_total":
        if offered_total is None:
            out["cost_reason"] = "no_offered_price"
        else:
            offered_decimal = american_to_decimal(offered_total)
    else:
        prices = [leg["offered"] for leg in legs]
        if any(price is None for price in prices):
            out["cost_reason"] = "no_offered_price"
        else:
            offered_decimal = _ONE
            for price in prices:
                offered_decimal *= american_to_decimal(price)
            if offered_decimal > MAX_DECIMAL_ODDS:
                offered_decimal = None
                out["cost_reason"] = "offered_out_of_range"
    if offered_decimal is not None:
        out["offered"] = price_formats(offered_decimal)
        out["cost_per_100"] = _cost(offered_decimal, fair_probability)
    return out
