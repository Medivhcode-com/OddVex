"""``leak.week``: what one week of the user's own bets cost beyond the vig (F03).

Every figure of the Leak Report comes from :func:`week`, run once per answer on plain
data: each bet's recorded values and, for a single bet, the archive rows it was priced
from at placement and at the close (P0.2's ``quotes`` and ``clock``). Pure: no clock, no
I/O; ``Decimal`` for money, floats only for the shown rates.

Definitions (``docs/features/f03.md``):

* **Paid above the best price** (a straight bet with one structured leg):
  ``stake x (1 - your price / best price at your books at placement)``, never below 0,
  rounded half up to the cent. ``your price`` is the bet's own recorded price. A bet is
  **at or above the best price** when ``your price >= best price``, compared before the
  dollars are rounded (a $1 bet a hair below the best price pays $0.00 above it, and is
  not).
* **Best price as recorded**: every archive price a bet is compared with (the best at
  placement and the best close) is first put at the precision a bet's price is recorded
  at, 6 decimal places rounded half up (``bets.storage.stored_odds``). A bet entered at
  exactly the best price (-120 is recorded as 1.833333) is then at it: $0.00 above it,
  counted at or above it, CLV 0.
* **CLV against the best close at your books**: ``your price / best price at your
  books at the last pregame capture - 1`` (the tracker's CLV arithmetic, 6 places; a
  zero is +0, never -0).
* **Results**: settled bets that are not void and have a recorded profit.
* **Rates** (share of stake paid above the best price, ROI, mean CLV) are ratio
  estimates ``sum(y) / sum(x)`` with a 95% normal interval by the delta method, given
  from :data:`MIN_INTERVAL_SAMPLE` bets and clamped to the range the rate can take.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .odds import price_formats
from .placement import checked_read, placement_best
from .tracker_bets import ODDS_QUANTUM, clv_fraction, shown_odds

#: Fewest pairs a rate's interval is given for.
MIN_INTERVAL_SAMPLE = 10
#: The normal quantile of a two-sided 95% interval.
Z95 = Decimal("1.96")
_CENT = Decimal("0.01")
_ZERO = Decimal(0)

WEEK_OUTPUTS = (
    "status",
    "bets_count",
    "max_bets",
    "min_interval_sample",
    "max_gap_seconds",
    "cost_priced",
    "cost_not_priced",
    "cost_at_or_better",
    "cost_overpaid",
    "cost_staked",
    "cost_share",
    "cost_share_low",
    "cost_share_high",
    "cost_interval_reason",
    "cost_reasons",
    "cost_reason_counts",
    "results_settled",
    "results_pending",
    "results_without_amount",
    "results_sample",
    "results_staked",
    "results_profit",
    "results_roi",
    "results_roi_low",
    "results_roi_high",
    "results_interval_reason",
    "type_keys",
    "type_bets",
    "type_settled",
    "type_sample",
    "type_staked",
    "type_profit",
    "type_roi",
    "type_roi_low",
    "type_roi_high",
    "type_interval_reasons",
    "clv_sample",
    "clv_beat_close",
    "clv_average",
    "clv_low",
    "clv_high",
    "clv_interval_reason",
    "clv_pending_close",
    "clv_not_priced",
    "clv_reasons",
    "clv_reason_counts",
    "bet_ids",
    "bet_stakes",
    "bet_your_prices",
    "bet_best_prices",
    "bet_best_book_keys",
    "bet_best_overall_prices",
    "bet_best_overall_book_keys",
    "bet_overpaid",
    "bet_cost_reasons",
    "bet_close_prices",
    "bet_close_book_keys",
    "bet_clvs",
    "bet_clv_reasons",
)

type Interval = tuple[float | None, float | None, float | None, str | None]


def as_recorded(price: Decimal) -> Decimal:
    """An archive price at the precision a bet's price is recorded at: 6 decimal places,
    rounded half up, the rule of ``bets.storage.stored_odds``. Comparing a recorded price
    with an unrounded one would put a bet at exactly -120 (1.833333) below -120
    (1.8333...)."""
    return price.quantize(ODDS_QUANTUM, rounding=ROUND_HALF_UP)


def _round6(value: Decimal) -> float:
    return round(float(value), 6)


def ratio_interval(
    ys: Sequence[Decimal], xs: Sequence[Decimal], lower: Decimal | None, upper: Decimal | None
) -> Interval:
    """``(rate, low, high, interval_reason)`` of the ratio ``sum(y) / sum(x)`` over pairs.

    No pairs, or ``sum(x) == 0``: all null. Fewer than :data:`MIN_INTERVAL_SAMPLE` pairs:
    the rate, no bounds, ``too_few_bets``. Every pair at the same ratio: the rate, no
    bounds, ``no_variation`` (a zero-width interval would look certain). Otherwise the
    delta-method interval: residuals ``e = y - R x``, ``s2 = sum(e^2) / (n - 1)``,
    ``se = sqrt(s2 / n) / mean(x)``, ``R -/+ 1.96 se``, each bound clamped to
    ``[lower, upper]``. In ``Decimal`` throughout; values rounded to 6 places."""
    n = len(ys)
    if n == 0:
        return None, None, None, None
    sx = _total(xs)
    if sx == 0:
        return None, None, None, None
    sy = _total(ys)
    rate = sy / sx
    shown = _round6(rate)
    if n < MIN_INTERVAL_SAMPLE:
        return shown, None, None, "too_few_bets"
    if all(y * xs[0] == ys[0] * x for y, x in zip(ys, xs, strict=True)):
        return shown, None, None, "no_variation"
    s2 = _total([(y - rate * x) ** 2 for y, x in zip(ys, xs, strict=True)]) / (n - 1)
    se = (s2 / n).sqrt() / (sx / n)
    low, high = rate - Z95 * se, rate + Z95 * se
    if lower is not None:
        low, high = max(low, lower), max(high, lower)
    if upper is not None:
        low, high = min(low, upper), min(high, upper)
    return shown, _round6(low), _round6(high), None


def _total(values: Sequence[Decimal]) -> Decimal:
    found = _ZERO
    for value in values:
        found += value
    return found


def _ranked(reasons: Sequence[str]) -> tuple[list[str], list[int]]:
    """Each reason and how many times it occurs: most first, then by name."""
    ranked = sorted(Counter(reasons).items(), key=lambda kv: (-kv[1], kv[0]))
    return [reason for reason, _ in ranked], [count for _, count in ranked]


def _read(bet: dict[str, Any], moment: str) -> tuple[Any, Any] | None:
    data = bet[moment]
    return checked_read(
        bet[f"{moment}_reason"],
        None if data is None else data["quotes"],
        None if data is None else data["clock"],
        f"bet {bet['id']} {moment}",
    )


def _priced_at(
    bet: dict[str, Any],
    moment: str,
    book_ids: Sequence[str],
    sportsbooks: Sequence[Sequence[str]],
    stale_name: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    """``(best at your books, best overall, reason)`` at one moment of a bet."""
    read = _read(bet, moment)
    if read is None:
        return None, None, bet[f"{moment}_reason"]
    leg = bet["leg"]
    if leg is None:
        raise ValueError(f"bet {bet['id']}: quotes without a leg")
    quotes, clock = read
    found = placement_best(
        quotes, clock, book_ids, sportsbooks, leg["market"], leg["outcome_key"], leg["line"]
    )
    reason = found["reason"]
    if reason == "stale_quotes":
        reason = stale_name
    return found["best"], found["best_overall"], reason


def _bet(
    bet: dict[str, Any], book_ids: Sequence[str], sportsbooks: Sequence[Sequence[str]]
) -> dict[str, Any]:
    price = shown_odds(Decimal(bet["price"]))
    stake = Decimal(bet["stake"])
    best, overall, cost_reason = _priced_at(
        bet, "placement", book_ids, sportsbooks, "stale_at_placement"
    )
    overpaid = None
    at_or_better = False
    if best is not None:
        best_price = as_recorded(best["price"])
        paid = stake * (1 - price / best_price)
        overpaid = max(paid, _ZERO).quantize(_CENT, rounding=ROUND_HALF_UP)
        # Compared before the dollars are rounded: a small stake a hair below the best
        # price pays $0.00 above it but was not at the best price.
        at_or_better = price >= best_price
    close, _, clv_reason = _priced_at(bet, "close", book_ids, sportsbooks, "stale_at_close")
    clv = None
    if close is not None:
        clv = clv_fraction(price, as_recorded(close["price"]))
        if clv is None:
            clv_reason = "price_out_of_range"
        elif clv == 0:
            clv = 0.0  # never -0.0
    return {
        "price": price,
        "stake": stake,
        "best": best,
        "overall": overall,
        "overpaid": overpaid,
        "at_or_better": at_or_better,
        "cost_reason": cost_reason,
        "close": close,
        "clv": clv,
        "clv_reason": clv_reason,
    }


def _results(bets: Sequence[dict[str, Any]]) -> dict[str, Any]:
    settled = [b for b in bets if b["status"] == "settled"]
    sample = [b for b in settled if b["result"] != "void" and b["profit"] is not None]
    stakes = [Decimal(b["stake"]) for b in sample]
    profits = [Decimal(b["profit"]) for b in sample]
    roi, low, high, reason = ratio_interval(profits, stakes, Decimal(-1), None)
    return {
        "bets": len(bets),
        "settled": len(settled),
        "pending": sum(1 for b in bets if b["status"] == "pending"),
        "without_amount": sum(1 for b in settled if b["profit"] is None),
        "sample": len(sample),
        "staked": float(_total(stakes)),
        "profit": float(_total(profits)),
        "roi": roi,
        "roi_low": low,
        "roi_high": high,
        "interval_reason": reason,
    }


def _formats(value: Decimal | None) -> dict[str, Any] | None:
    return None if value is None else price_formats(value)


def week(
    bets: Sequence[dict[str, Any]],
    book_ids: Sequence[str],
    sportsbooks: Sequence[Sequence[str]],
    max_bets: int,
    max_gap_seconds: int,
) -> dict[str, Any]:
    """``leak.week``: every figure of one week's Leak Report.

    ``bets`` in load order, each ``{id, bet_type, status, result, stake, profit, price,
    placement_reason, close_reason, leg, placement, close}``: money and the price as
    text, ``leg`` ``{market, outcome_key, line}`` of a single bet, ``placement`` and
    ``close`` ``{quotes, clock}`` or null exactly when the matching reason is set (a
    disagreement raises). ``book_ids`` are the user's books as provider ids and
    ``sportsbooks`` the ``[id, key]`` pairs. Above ``max_bets`` bets every cost and CLV
    figure is null and the per-bet lists are empty; the results are given as usual.
    ``max_gap_seconds`` is the archive's gap limit, echoed for the reason text."""
    over = len(bets) > max_bets
    out: dict[str, Any] = {
        "status": "too_many_bets" if over else "ok",
        "bets_count": len(bets),
        "max_bets": max_bets,
        "min_interval_sample": MIN_INTERVAL_SAMPLE,
        "max_gap_seconds": max_gap_seconds,
    }
    figures = [] if over else [_bet(bet, book_ids, sportsbooks) for bet in bets]

    # ------------------------------------------------------------------ cost
    priced = [f for f in figures if f["overpaid"] is not None]
    share = ratio_interval(
        [f["overpaid"] for f in priced], [f["stake"] for f in priced], _ZERO, Decimal(1)
    )
    cost_reasons, cost_counts = _ranked([f["cost_reason"] for f in figures if f["cost_reason"]])
    cost: dict[str, Any] = {
        "cost_priced": len(priced),
        "cost_not_priced": len(figures) - len(priced),
        "cost_at_or_better": sum(1 for f in priced if f["at_or_better"]),
        "cost_overpaid": float(_total([f["overpaid"] for f in priced])),
        "cost_staked": float(_total([f["stake"] for f in priced])),
        "cost_share": share[0],
        "cost_share_low": share[1],
        "cost_share_high": share[2],
        "cost_interval_reason": share[3],
        "cost_reasons": cost_reasons,
        "cost_reason_counts": cost_counts,
    }
    out.update(_nulled(cost) if over else cost)

    # --------------------------------------------------------------- results
    whole = _results(bets)
    for name in ("settled", "pending", "without_amount", "sample", "staked", "profit"):
        out[f"results_{name}"] = whole[name]
    for name in ("roi", "roi_low", "roi_high", "interval_reason"):
        out[f"results_{name}"] = whole[name]
    by_type: dict[str, list[dict[str, Any]]] = {}
    for bet in bets:
        by_type.setdefault(bet["bet_type"], []).append(bet)
    types = sorted(by_type, key=lambda key: (-len(by_type[key]), key))
    groups = [_results(by_type[key]) for key in types]
    out["type_keys"] = types
    for name in ("bets", "settled", "sample", "staked", "profit", "roi", "roi_low", "roi_high"):
        out[f"type_{name}"] = [group[name] for group in groups]
    out["type_interval_reasons"] = [group["interval_reason"] for group in groups]

    # ------------------------------------------------------------------- CLV
    with_clv = [f for f in figures if f["clv"] is not None]
    average = ratio_interval(
        [Decimal(str(f["clv"])) for f in with_clv],
        [Decimal(1)] * len(with_clv),
        Decimal(-1),
        None,
    )
    pending = [f for f in figures if f["clv_reason"] == "not_closed"]
    others = [f["clv_reason"] for f in figures if f["clv_reason"] not in (None, "not_closed")]
    clv_reasons, clv_counts = _ranked(others)
    clv: dict[str, Any] = {
        "clv_sample": len(with_clv),
        "clv_beat_close": sum(1 for f in with_clv if f["clv"] > 0),
        "clv_average": average[0],
        "clv_low": average[1],
        "clv_high": average[2],
        "clv_interval_reason": average[3],
        "clv_pending_close": len(pending),
        "clv_not_priced": len(others),
        "clv_reasons": clv_reasons,
        "clv_reason_counts": clv_counts,
    }
    out.update(_nulled(clv) if over else clv)

    # --------------------------------------------------------------- per bet
    def column(pick: Callable[[dict[str, Any], dict[str, Any]], Any]) -> list[Any]:
        return [pick(bet, f) for bet, f in zip(bets, figures, strict=False)] if not over else []

    def key_of(best: dict[str, Any] | None) -> str | None:
        return None if best is None else best["book_key"]

    def price_of(best: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if best is None else _formats(best["price"])

    out["bet_ids"] = column(lambda b, f: b["id"])
    out["bet_stakes"] = column(lambda b, f: float(f["stake"]))
    out["bet_your_prices"] = column(lambda b, f: _formats(f["price"]))
    out["bet_best_prices"] = column(lambda b, f: price_of(f["best"]))
    out["bet_best_book_keys"] = column(lambda b, f: key_of(f["best"]))
    out["bet_best_overall_prices"] = column(lambda b, f: price_of(f["overall"]))
    out["bet_best_overall_book_keys"] = column(lambda b, f: key_of(f["overall"]))
    out["bet_overpaid"] = column(
        lambda b, f: None if f["overpaid"] is None else float(f["overpaid"])
    )
    out["bet_cost_reasons"] = column(lambda b, f: f["cost_reason"])
    out["bet_close_prices"] = column(lambda b, f: price_of(f["close"]))
    out["bet_close_book_keys"] = column(lambda b, f: key_of(f["close"]))
    out["bet_clvs"] = column(lambda b, f: f["clv"])
    out["bet_clv_reasons"] = column(lambda b, f: f["clv_reason"])
    return {name: out[name] for name in WEEK_OUTPUTS}


def _nulled(section: dict[str, Any]) -> dict[str, Any]:
    return dict.fromkeys(section)


__all__ = ["MIN_INTERVAL_SAMPLE", "WEEK_OUTPUTS", "as_recorded", "ratio_interval", "week"]
