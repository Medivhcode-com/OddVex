"""Open scorecards (F12): one value flag scored against the closing line and the result,
and the figures of a series of such records. Pure: no clock, no I/O.

``value_flag_v1`` takes one ``flag`` input, everything a record is computed from:

* ``market``, ``keys`` (outcome keys joined by ``|``), ``outcome`` and ``group_line``: the
  comparison group of the value screen (``market._value_groups``: the home line for a
  spread, the points for a total, null for a moneyline) and the outcome flagged in it;
* ``flagged``: ``{"captured_at", "quotes", "clock"}``, the archived quotes and clock of the
  capture that flagged it;
* ``closing``: the same at the closing capture, or null when there is no valid close;
* ``final``: ``{"home", "away"}``, the provider's final score, or null.

The result is graded with the outcome's own line (the ``line`` output: for an away spread
the negative of ``group_line``), never with the group key.

``series_summary_v1`` takes ``facts``, one ``[record_id, game_id, consensus_probability,
edge, clv, result, closing_reason]`` per record in id order. Records of one game share its
final score and closing move, so every interval is game-clustered and never narrower than
the independent one, and every figure over fewer than ``min_sample`` records or
``min_games`` games is withheld (null).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from .errors import QuantError
from .grading import grade_leg
from .market import Clock, Quote, value_best_vs_consensus, value_group
from .novig import no_vig
from .odds import american_to_decimal
from .value import MIN_CONSENSUS_BOOKS

#: Edges of the calibration bins of the predicted probability; the last bin is closed.
BIN_EDGES: tuple[float, ...] = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)

VALUE_FLAG_OUTPUTS: tuple[str, ...] = (
    "book_key",
    "outcome_key",
    "line",
    "best_price",
    "consensus_probability",
    "books_in_consensus",
    "edge",
    "breakeven_probability",
    "stale_after_seconds",
    "closing_probability",
    "closing_books",
    "clv",
    "beat_close",
    "closing_reason",
    "result",
)

CLOSING_REASONS: tuple[str, ...] = (
    "no_closing_capture",
    "line_not_quoted_at_close",
    "too_few_books_at_close",
)


def _close(
    closing: dict[str, Any] | None,
    market: str,
    group_line: float | None,
    keys: str,
    index: int,
) -> tuple[float | None, int | None, str | None]:
    """(closing probability, closing books, reason): the mean multiplicative no-vig
    probability of the outcome over every usable book of the same group at the close."""
    if closing is None:
        return None, None, "no_closing_capture"
    quotes: Sequence[Quote] = closing["quotes"]
    clock: Clock = closing["clock"]
    group = value_group(quotes, clock, market, group_line, keys)
    if group is None:
        return None, None, "line_not_quoted_at_close"
    if len(group) < MIN_CONSENSUS_BOOKS:
        return None, None, "too_few_books_at_close"
    total = 0.0
    for row in group:
        total += no_vig(row.prices).fair_probabilities[index]
    return round(total / len(group), 6), len(group), None


def value_flag_v1(flag: dict[str, Any]) -> dict[str, Any]:
    """``scorecard.value_flag``: the flag as the value method computed it at the capture,
    its comparison with the closing line and its result."""
    market = flag["market"]
    keys = flag["keys"]
    outcome = flag["outcome"]
    group_line = flag["group_line"]
    flagged = flag["flagged"]
    found = value_best_vs_consensus(
        flagged["quotes"], flagged["clock"], market, group_line, keys, outcome
    )
    index = keys.split("|").index(outcome)
    closing_probability, closing_books, reason = _close(
        flag["closing"], market, group_line, keys, index
    )
    clv: float | None = None
    beat: bool | None = None
    if closing_probability is not None:
        exact = american_to_decimal(found["best_price"]["american"])
        clv = round(float(exact) * closing_probability - 1, 6)
        beat = clv > 0
    final = flag["final"]
    result = (
        None
        if final is None
        else grade_leg(
            market,
            outcome,
            found["line"],
            final["home"],
            final["away"],
            three_way="draw" in keys.split("|"),
        )
    )
    return {
        **found,
        "closing_probability": closing_probability,
        "closing_books": closing_books,
        "clv": clv,
        "beat_close": beat,
        "closing_reason": reason,
        "result": result,
    }


# ------------------------------------------------------------------ the series
def _wilson_real(p: float, n: float, z: float) -> tuple[float, float]:
    """The Wilson score interval at a proportion ``p`` and a real-valued size ``n``: the
    formula of ``hitrate.wilson_interval``, which it equals for a whole ``n``."""
    z2 = z * z
    denominator = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denominator
    half_width = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denominator
    low = 0.0 if p == 0 else max(0.0, centre - half_width)
    high = 1.0 if p == 1 else min(1.0, centre + half_width)
    return low, high


def _cluster_se(values: Sequence[tuple[int, float]], mean: float) -> float:
    """The cluster-robust standard error of the mean of ``(game, y)`` pairs."""
    sums: dict[int, float] = {}
    for game, y in values:
        sums[game] = sums.get(game, 0.0) + (y - mean)
    games = len(sums)
    total = 0.0
    for value in sums.values():
        total += value * value
    return math.sqrt(games / (games - 1) * total) / len(values)


def _figure(
    values: Sequence[tuple[int, float]], min_sample: int, min_games: int, z: float, rate: bool
) -> tuple[int, int, float | None, float | None, float | None]:
    """(n, games, value, ci_low, ci_high) of the mean or rate of ``(game, y)`` pairs, the
    value and interval null below ``min_sample`` records or ``min_games`` games."""
    n = len(values)
    games = len({game for game, _ in values})
    if n < min_sample or games < min_games:
        return n, games, None, None, None
    total = 0.0
    for _, y in values:
        total += y
    mean = total / n
    se_cl = _cluster_se(values, mean)
    squares = 0.0
    for _, y in values:
        squares += (y - mean) * (y - mean)
    #: the independent standard error, s / sqrt(n) with the sample standard deviation s:
    #: with one record per game it equals ``se_cl`` exactly.
    se_iid = math.sqrt(squares / (n - 1)) / math.sqrt(n)
    if rate:
        # Design effect against the same independent variance, so one record per game
        # gives deff = 1 and the plain Wilson interval.
        deff = 1.0 if mean in (0.0, 1.0) else max(1.0, (se_cl * se_cl) / (se_iid * se_iid))
        low, high = _wilson_real(mean, n / deff, z)
        return n, games, round(mean, 6), round(low, 6), round(high, 6)
    half = z * max(se_iid, se_cl)
    return n, games, round(mean, 6), round(mean - half, 6), round(mean + half, 6)


SERIES_SUMMARY_OUTPUTS: tuple[str, ...] = (
    "records",
    "games",
    "min_sample",
    "min_games",
    "confidence_level",
    "edge_n",
    "edge_games",
    "edge_mean",
    "edge_ci_low",
    "edge_ci_high",
    "clv_n",
    "clv_games",
    "clv_mean",
    "clv_ci_low",
    "clv_ci_high",
    "beat_n",
    "beat_games",
    "beat_count",
    "beat_rate",
    "beat_ci_low",
    "beat_ci_high",
    "won",
    "lost",
    "push",
    "no_result",
    "no_closing_capture",
    "line_not_quoted_at_close",
    "too_few_books_at_close",
    "bin_low",
    "bin_high",
    "bin_n",
    "bin_games",
    "bin_mean_predicted",
    "bin_won",
    "bin_rate",
    "bin_ci_low",
    "bin_ci_high",
)

#: Two-sided confidence levels of the z values the method accepts.
_LEVELS = {1.96: 0.95}


def _bin(probability: float) -> int:
    for index in range(len(BIN_EDGES) - 2):
        if probability < BIN_EDGES[index + 1]:
            return index
    return len(BIN_EDGES) - 2


def series_summary_v1(
    facts: Sequence[Sequence[Any]], min_sample: int, min_games: int, z: float
) -> dict[str, Any]:
    """``scorecard.series_summary``: counts, the mean edge at the flag, the mean CLV, the
    share that beat the close, the results and the calibration of a series' records."""
    if min_sample < 2 or min_games < 2:
        raise QuantError("min_sample and min_games must be at least 2", code="invalid_sample")
    if z not in _LEVELS:
        raise QuantError("z must be 1.96", code="invalid_sample")
    edge: list[tuple[int, float]] = []
    clv: list[tuple[int, float]] = []
    beat: list[tuple[int, float]] = []
    results = {"won": 0, "lost": 0, "push": 0, "no_result": 0}
    reasons = dict.fromkeys(CLOSING_REASONS, 0)
    bins: list[list[tuple[int, float, float]]] = [[] for _ in range(len(BIN_EDGES) - 1)]
    games: set[int] = set()
    for _record, game, probability, flag_edge, flag_clv, result, reason in facts:
        games.add(game)
        edge.append((game, float(flag_edge)))
        if flag_clv is not None:
            clv.append((game, float(flag_clv)))
            beat.append((game, 1.0 if flag_clv > 0 else 0.0))
        if reason is not None:
            reasons[reason] += 1
        results["no_result" if result is None else result] += 1
        if result in ("won", "lost"):
            bins[_bin(probability)].append(
                (game, float(probability), 1.0 if result == "won" else 0.0)
            )
    out: dict[str, Any] = {
        "records": len(facts),
        "games": len(games),
        "min_sample": min_sample,
        "min_games": min_games,
        "confidence_level": _LEVELS[z],
    }
    for name, values in (("edge", edge), ("clv", clv)):
        n, g, mean, low, high = _figure(values, min_sample, min_games, z, rate=False)
        out.update(
            {
                f"{name}_n": n,
                f"{name}_games": g,
                f"{name}_mean": mean,
                f"{name}_ci_low": low,
                f"{name}_ci_high": high,
            }
        )
    n, g, rate, low, high = _figure(beat, min_sample, min_games, z, rate=True)
    beat_count = 0
    for _, hit in beat:
        beat_count += int(hit)
    out.update(
        {
            "beat_n": n,
            "beat_games": g,
            "beat_count": beat_count,
            "beat_rate": rate,
            "beat_ci_low": low,
            "beat_ci_high": high,
        }
    )
    out.update(results)
    out.update(reasons)
    columns: dict[str, list[Any]] = {
        name: []
        for name in (
            "bin_n",
            "bin_games",
            "bin_mean_predicted",
            "bin_won",
            "bin_rate",
            "bin_ci_low",
            "bin_ci_high",
        )
    }
    for members in bins:
        outcomes = [(game, won) for game, _, won in members]
        n, g, rate, low, high = _figure(outcomes, min_sample, min_games, z, rate=True)
        predicted = [(game, p) for game, p, _ in members]
        mean_predicted = None
        if rate is not None:
            total = 0.0
            for _, p in predicted:
                total += p
            mean_predicted = round(total / len(predicted), 6)
        won = 0
        for _, hit in outcomes:
            won += int(hit)
        columns["bin_n"].append(n)
        columns["bin_games"].append(g)
        columns["bin_mean_predicted"].append(mean_predicted)
        columns["bin_won"].append(won)
        columns["bin_rate"].append(rate)
        columns["bin_ci_low"].append(low)
        columns["bin_ci_high"].append(high)
    return {
        **out,
        "bin_low": list(BIN_EDGES[:-1]),
        "bin_high": list(BIN_EDGES[1:]),
        **columns,
    }
