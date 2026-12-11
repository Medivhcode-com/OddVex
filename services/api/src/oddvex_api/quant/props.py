"""Player prop research over plain provider records (moved from ``board.py``).

Inputs are plain JSON data, as calculation provenance records them (P0.2):

* ``offers``: ``[[sportsbook_id, provider_status, last_updated, line, over_american,
  under_american], ...]`` in provider order, every book included;
* ``clock``: as in :mod:`.market`;
* ``log``: ``[[event_id, is_home, opponent_team_id, value], ...]``, the player's games with
  the market, most recent first, as the provider lists them;
* ``recent_values``: the first (at most) ten values of that log;
* ``trend_log``: ``log`` with a fifth column, ``overtime``: True when the game went past
  regulation, False when it did not, None when the provider does not report it (F10).

Pure: no clock, no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction
from statistics import median
from typing import Any

from .hitrate import hit_rate, wilson_interval
from .market import Clock, api_status, consensus_line, is_stale
from .odds import american_to_decimal, price_formats

_WINDOW_SIZES = {"5": 5, "10": 10, "20": 20}
#: The prop board's recent window.
BOARD_WINDOW = 10

type Offer = Sequence[Any]
type LogEntry = Sequence[Any]


def _rows(
    offers: Sequence[Offer], clock: Clock
) -> list[tuple[str, str, bool, Any, Decimal | None, Decimal | None]]:
    rows = []
    for book, provider_status, updated, line, over_american, under_american in offers:
        status = api_status(provider_status)
        priced = status != "unavailable" and line is not None
        over = american_to_decimal(over_american) if priced and over_american is not None else None
        under = (
            american_to_decimal(under_american) if priced and under_american is not None else None
        )
        stale = status != "unavailable" and is_stale(updated, clock)
        rows.append((book, status, stale, line, over, under))
    return rows


def _judged(offers: Sequence[Offer], clock: Clock) -> dict[str, Any]:
    """Offer rows, the consensus line, the compared offers and the best over / under."""
    rows = _rows(offers, clock)
    usable = [i for i, r in enumerate(rows) if r[1] == "open" and not r[2] and r[3] is not None]
    line = consensus_line([rows[i][3] for i in usable])
    compared = {i for i in usable if rows[i][3] == line}
    overs = [rows[i][4] for i in compared]
    unders = [rows[i][5] for i in compared]
    best_over = max((p for p in overs if p is not None), default=None)
    best_under = max((p for p in unders if p is not None), default=None)
    over_marks = [
        i in compared and r[4] is not None and r[4] == best_over for i, r in enumerate(rows)
    ]
    under_marks = [
        i in compared and r[5] is not None and r[5] == best_under for i, r in enumerate(rows)
    ]
    return {"rows": rows, "line": line, "over_marks": over_marks, "under_marks": under_marks}


def offer_rows(offers: Sequence[Offer], clock: Clock) -> dict[str, Any]:
    """``prop.offer_rows``: each book's offer as shown, with staleness and best marks."""
    judged = _judged(offers, clock)
    rows = judged["rows"]
    return {
        "book_keys": [r[0] for r in rows],
        "stale": [r[2] for r in rows],
        "best_over_marks": judged["over_marks"],
        "best_under_marks": judged["under_marks"],
        "lines": [r[3] if r[1] != "unavailable" else None for r in rows],
        "over": [price_formats(r[4]) if r[4] is not None else None for r in rows],
        "under": [price_formats(r[5]) if r[5] is not None else None for r in rows],
    }


def offers_consensus_line(offers: Sequence[Offer], clock: Clock) -> dict[str, Any]:
    """``prop.consensus_line``: most common line among open, non-stale offers."""
    return {"line": _judged(offers, clock)["line"]}


def best_prices(offers: Sequence[Offer], clock: Clock) -> dict[str, Any]:
    """``prop.best_prices``: best over and under on the consensus line and their books (the
    first book in provider order wins a tie)."""
    judged = _judged(offers, clock)
    rows = judged["rows"]
    over = next((i for i, mark in enumerate(judged["over_marks"]) if mark), None)
    under = next((i for i, mark in enumerate(judged["under_marks"]) if mark), None)
    return {
        "over": price_formats(rows[over][4]) if over is not None else None,
        "under": price_formats(rows[under][5]) if under is not None else None,
        "over_book": rows[over][0] if over is not None else None,
        "under_book": rows[under][0] if under is not None else None,
    }


def select_games(
    log: Sequence[LogEntry], window: str, split: str, opponent: str | None
) -> list[LogEntry]:
    """The games of ``log`` in the split, cut to the most recent ``window`` games."""
    if split == "home":
        selected = [e for e in log if e[1]]
    elif split == "away":
        selected = [e for e in log if not e[1]]
    elif split == "vs_opponent":
        selected = [e for e in log if opponent and e[2] == opponent]
    else:
        selected = list(log)
    if window in _WINDOW_SIZES:
        selected = selected[: _WINDOW_SIZES[window]]
    return selected


def game_log(
    log: Sequence[LogEntry], window: str, split: str, opponent: str | None
) -> dict[str, Any]:
    """``prop.game_log``: the selected games' values, as given."""
    selected = select_games(log, window, split, opponent)
    return {"event_ids": [e[0] for e in selected], "values": [e[3] for e in selected]}


def _grading_line(offers: Sequence[Offer], clock: Clock, log: Sequence[LogEntry]) -> float:
    line = _judged(offers, clock)["line"]
    if line is not None:
        return float(line)
    season = [e[3] for e in log]
    base = median(season) if season else 0.0
    return float(int(base)) + 0.5


def grading_line(offers: Sequence[Offer], clock: Clock, log: Sequence[LogEntry]) -> dict[str, Any]:
    """``prop.grading_line``: the consensus line, or without one the season median truncated
    to a whole number plus 0.5."""
    line = _judged(offers, clock)["line"]
    return {"line": line if line is not None else _grading_line(offers, clock, log)}


def _round(value: float | None, places: int) -> float | None:
    return round(value, places) if value is not None else None


def player_hit_rate(
    offers: Sequence[Offer],
    clock: Clock,
    log: Sequence[LogEntry],
    window: str,
    split: str,
    opponent: str | None,
) -> dict[str, Any]:
    """``prop.hit_rate``: games over the grading line among the selected games (pushes
    excluded), with a 95% Wilson interval; rates rounded to 4 places."""
    line = _judged(offers, clock)["line"]
    graded = line if line is not None else _grading_line(offers, clock, log)
    rate = hit_rate([e[3] for e in select_games(log, window, split, opponent)], graded, "over")
    return {
        "over_count": rate.hits,
        "under_count": rate.misses,
        "pushes": rate.pushes,
        "sample_size": rate.sample_size,
        "rate": _round(rate.rate, 4),
        "ci_low": _round(rate.ci_low, 4),
        "ci_high": _round(rate.ci_high, 4),
    }


def _mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def averages(
    log: Sequence[LogEntry], window: str, split: str, opponent: str | None
) -> dict[str, Any]:
    """``prop.averages``: means rounded to 2 places over the selected games, the season,
    home games, away games and games against the next opponent."""
    return {
        "window": _mean([e[3] for e in select_games(log, window, split, opponent)]),
        "season": _mean([e[3] for e in log]),
        "home": _mean([e[3] for e in log if e[1]]),
        "away": _mean([e[3] for e in log if not e[1]]),
        "vs_opponent": _mean([e[3] for e in log if opponent and e[2] == opponent]),
    }


def board_hit_rate(
    offers: Sequence[Offer], clock: Clock, recent_values: Sequence[float]
) -> dict[str, Any]:
    """``prop.board_hit_rate``: share of the recent games over the consensus line (4 places),
    the count over and the sample (pushes excluded); null, 0 and 0 without a line."""
    line = _judged(offers, clock)["line"]
    if line is None:
        return {"rate": None, "over_count": 0, "sample_size": 0}
    rate = hit_rate(list(recent_values), line, "over")
    return {"rate": _round(rate.rate, 4), "over_count": rate.hits, "sample_size": rate.sample_size}


# --------------------------------------------------------------- trend stress test (F10)
#: A change of the recent hit rate of at least this much (10 percentage points) is material.
TREND_MATERIAL_CHANGE = Fraction(1, 10)

#: The verdicts of ``prop.trend_stress``, chosen from its two flags only.
TREND_VERDICTS = (
    "no_games",
    "fragile_both",
    "fragile_loo",
    "fragile_ot",
    "holds_ot_unknown",
    "holds",
)


def _ratio(hits: int, games: int) -> Fraction | None:
    return Fraction(hits, games) if games else None


def _sign(value: Fraction) -> int:
    return (value > 0) - (value < 0)


def _material(r: Fraction, b: Fraction, r2: Fraction | None, b2: Fraction | None) -> bool:
    """Whether ``(r2, b2)`` (recent, baseline) changes the result ``(r, b)`` materially: no
    recent game remains; the recent rate moves by at least :data:`TREND_MATERIAL_CHANGE`
    (read at call time); or the recent rate stops sitting on the same side of the baseline
    (above, or below: level is neither)."""
    if r2 is None:
        return True
    if abs(r2 - r) >= TREND_MATERIAL_CHANGE:
        return True
    side = _sign(r - b)
    return side != 0 and (b2 is None or _sign(r2 - b2) != side)


def _tally(rows: Sequence[LogEntry], line: float) -> tuple[int, int]:
    """Games over ``line`` and graded games (pushes excluded)."""
    graded = [row for row in rows if row[3] != line]
    return sum(1 for row in graded if row[3] > line), len(graded)


def _rate4(value: Fraction | None) -> float | None:
    return _round(float(value), 4) if value is not None else None


def trend_stress(
    offers: Sequence[Offer],
    clock: Clock,
    trend_log: Sequence[LogEntry],
    window: str,
    split: str,
    opponent: str | None,
) -> dict[str, Any]:
    """``prop.trend_stress``: the hit rate of the selected games (recent) beside every logged
    game in the same split (baseline), the graded games they share, both rates with any one
    graded game of the baseline dropped from every sample it is in, and both rates without
    games past regulation; a flag for each check and a verdict from the two flags.

    Graded on the line of ``prop.hit_rate``. Every comparison is on exact fractions; rates
    are rounded to 4 places. A dropped or excluded game is never replaced by an older one.
    An unreported overtime marker (``None``) is never read as "no overtime": the overtime
    check then answers that it cannot be made."""
    line = _judged(offers, clock)["line"]
    graded_line = float(line) if line is not None else _grading_line(offers, clock, trend_log)
    tagged = [[*row, index] for index, row in enumerate(trend_log)]
    recent = select_games(tagged, window, split, opponent)
    base = select_games(tagged, "season", split, opponent)
    h, n = _tally(recent, graded_line)
    big_h, big_n = _tally(base, graded_line)
    r, b = _ratio(h, n), _ratio(big_h, big_n)
    ci_low, ci_high = wilson_interval(big_h, big_n) if big_n else (None, None)
    recent_graded = {row[5] for row in recent if row[3] != graded_line}
    shared = len(recent_graded & {row[5] for row in base if row[3] != graded_line})
    same_games = [row[5] for row in recent] == [row[5] for row in base]

    loo_flag: bool | None = None
    loo_low = loo_high = loo_base_low = loo_base_high = None
    if r is not None and b is not None:
        older_hits, older_misses = big_h - h, (big_n - n) - (big_h - h)
        cases: list[tuple[Fraction | None, Fraction | None]] = []
        recent_cases: list[Fraction | None] = []
        if h > 0:  # a recent hit leaves both samples
            cases.append((_ratio(h - 1, n - 1), _ratio(big_h - 1, big_n - 1)))
            recent_cases.append(cases[-1][0])
        if n - h > 0:  # a recent miss leaves both samples
            cases.append((_ratio(h, n - 1), _ratio(big_h, big_n - 1)))
            recent_cases.append(cases[-1][0])
        if older_hits > 0:  # an older hit leaves the baseline only
            cases.append((r, _ratio(big_h - 1, big_n - 1)))
        if older_misses > 0:
            cases.append((r, _ratio(big_h, big_n - 1)))
        loo_flag = any(_material(r, b, r2, b2) for r2, b2 in cases)
        defined = [rate for rate in recent_cases if rate is not None]
        if defined:
            loo_low, loo_high = min(defined), max(defined)
        baselines = [b2 for _, b2 in cases if b2 is not None]
        if baselines:
            loo_base_low, loo_base_high = min(baselines), max(baselines)

    unknown = sum(1 for row in base if row[4] is None)
    reported = unknown == 0
    ot: dict[str, Any] = dict.fromkeys(
        (
            "ot_recent_games",
            "ot_baseline_games",
            "ot_recent_over_count",
            "ot_recent_sample_size",
            "ot_recent_rate",
            "ot_baseline_over_count",
            "ot_baseline_sample_size",
            "ot_baseline_rate",
            "ot_flag",
        )
    )
    if reported:
        h2, n2 = _tally([row for row in recent if row[4] is not True], graded_line)
        big_h2, big_n2 = _tally([row for row in base if row[4] is not True], graded_line)
        r2, b2 = _ratio(h2, n2), _ratio(big_h2, big_n2)
        ot.update(
            ot_recent_games=sum(1 for row in recent if row[4] is True),
            ot_baseline_games=sum(1 for row in base if row[4] is True),
            ot_recent_over_count=h2,
            ot_recent_sample_size=n2,
            ot_recent_rate=_rate4(r2),
            ot_baseline_over_count=big_h2,
            ot_baseline_sample_size=big_n2,
            ot_baseline_rate=_rate4(b2),
            ot_flag=_material(r, b, r2, b2) if r is not None and b is not None else None,
        )

    if n == 0:
        verdict = "no_games"
    elif loo_flag and ot["ot_flag"]:
        verdict = "fragile_both"
    elif loo_flag:
        verdict = "fragile_loo"
    elif ot["ot_flag"]:
        verdict = "fragile_ot"
    elif not reported:
        verdict = "holds_ot_unknown"
    else:
        verdict = "holds"
    return {
        "as_of": clock["now"],
        "line": graded_line,
        "recent_over_count": h,
        "recent_sample_size": n,
        "recent_rate": _rate4(r),
        "baseline_over_count": big_h,
        "baseline_sample_size": big_n,
        "baseline_rate": _rate4(b),
        "baseline_ci_low": _round(ci_low, 4),
        "baseline_ci_high": _round(ci_high, 4),
        "shared_games": shared,
        "same_games": same_games,
        "material_change": float(TREND_MATERIAL_CHANGE),
        "loo_flag": loo_flag,
        "loo_rate_low": _rate4(loo_low),
        "loo_rate_high": _rate4(loo_high),
        "loo_baseline_rate_low": _rate4(loo_base_low),
        "loo_baseline_rate_high": _rate4(loo_base_high),
        "ot_reported": reported,
        "ot_unknown_games": unknown,
        **ot,
        "verdict": verdict,
    }
