"""Player prop research over plain provider records (moved from ``board.py``).

Inputs are plain JSON data, as calculation provenance records them (P0.2):

* ``offers``: ``[[sportsbook_id, provider_status, last_updated, line, over_american,
  under_american], ...]`` in provider order, every book included;
* ``clock``: as in :mod:`.market`;
* ``log``: ``[[event_id, is_home, opponent_team_id, value], ...]``, the player's games with
  the market, most recent first, as the provider lists them;
* ``recent_values``: the first (at most) ten values of that log.

Pure: no clock, no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from statistics import median
from typing import Any

from .hitrate import hit_rate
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
