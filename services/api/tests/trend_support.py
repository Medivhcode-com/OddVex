"""Synthetic fixtures of the trend stress test (F10).

``data/fixtures/trend_stress_logs.sample.json`` holds one seeded 40-game log per league in
the vendor wire format, read through ``normalize_game_log`` so the ``overtime`` field of the
game log contract is exercised end to end. Every log has the same pattern, newest first (O
over, U under, ``*`` past regulation): games 1 to 5 ``O* O* O U O``; games 6 to 20: 8 O then
7 U; games 21 to 40: 8 O then 12 U. Each line is also the log's season-median line.

``EXPECTED`` holds the outputs worked out by hand for each request of the "Done when" test;
they are the same for each league.
"""

from __future__ import annotations

import json
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from oddvex_api.providers import GameLogEntry
from oddvex_api.providers.normalize import normalize_game_log
from oddvex_api.quant.hitrate import hit_rate
from oddvex_api.quant.props import select_games

FIXTURE = (
    Path(__file__).resolve().parents[3] / "data" / "fixtures" / "trend_stress_logs.sample.json"
)
LEAGUES = ("nba", "nfl", "mlb", "nhl", "soccer")

#: Newest first: (over, past regulation).
PATTERN: list[tuple[bool, bool]] = (
    [(True, True), (True, True), (True, False), (False, False), (True, False)]
    + [(True, False)] * 8
    + [(False, False)] * 7
    + [(True, False)] * 8
    + [(False, False)] * 12
)


def seeded_logs() -> dict[str, dict[str, Any]]:
    """The fixture file's entries by league: ``league``, ``market``, ``line`` and ``log``
    (the vendor payload)."""
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return {entry["league"]: entry for entry in document["logs"]}


def seeded_entries(
    league: str, fetched_at: datetime, *, markers: bool = True
) -> list[GameLogEntry]:
    """That league's log as provider records; ``markers=False`` sets every ``overtime`` to
    false (the same games, none past regulation)."""
    entries = normalize_game_log(seeded_logs()[league]["log"], "fixture", fetched_at)
    if markers:
        return entries
    return [entry.model_copy(update={"overtime": False}) for entry in entries]


def pattern_rows(
    over: float = 26.0, under: float = 22.0, *, markers: bool = True
) -> list[list[Any]]:
    """``PATTERN`` as ``trend_log`` rows (``[event_id, is_home, opponent, value, overtime]``)."""
    return [
        [f"e{i + 1}", i % 2 == 0, "t_a", over if is_over else under, overtime and markers]
        for i, (is_over, overtime) in enumerate(PATTERN)
    ]


_LOO_BASELINE = {"loo_baseline_rate_low": 0.4872, "loo_baseline_rate_high": 0.5128}

#: request -> (query parameters, markers on, the outputs worked out by hand).
EXPECTED: dict[str, tuple[dict[str, str], bool, dict[str, Any]]] = {
    "window_5": (
        {"window": "5"},
        True,
        {
            "recent_over_count": 4,
            "recent_sample_size": 5,
            "recent_rate": 0.8,
            "baseline_over_count": 20,
            "baseline_sample_size": 40,
            "baseline_rate": 0.5,
            "shared_games": 5,
            "same_games": False,
            "loo_flag": True,
            "loo_rate_low": 0.75,
            "loo_rate_high": 1.0,
            **_LOO_BASELINE,
            "ot_reported": True,
            "ot_unknown_games": 0,
            "ot_recent_games": 2,
            "ot_baseline_games": 2,
            "ot_recent_over_count": 2,
            "ot_recent_sample_size": 3,
            "ot_recent_rate": 0.6667,
            "ot_baseline_over_count": 18,
            "ot_baseline_sample_size": 38,
            "ot_baseline_rate": 0.4737,
            "ot_flag": True,
            "verdict": "fragile_both",
        },
    ),
    "window_20": (
        {"window": "20"},
        True,
        {
            "recent_over_count": 12,
            "recent_sample_size": 20,
            "recent_rate": 0.6,
            "baseline_over_count": 20,
            "baseline_sample_size": 40,
            "baseline_rate": 0.5,
            "shared_games": 20,
            "same_games": False,
            "loo_flag": False,
            "loo_rate_low": 0.5789,
            "loo_rate_high": 0.6316,
            **_LOO_BASELINE,
            "ot_reported": True,
            "ot_unknown_games": 0,
            "ot_recent_games": 2,
            "ot_baseline_games": 2,
            "ot_recent_over_count": 10,
            "ot_recent_sample_size": 18,
            "ot_recent_rate": 0.5556,
            "ot_baseline_over_count": 18,
            "ot_baseline_sample_size": 38,
            "ot_baseline_rate": 0.4737,
            "ot_flag": False,
            "verdict": "holds",
        },
    ),
    "window_5_no_markers": (
        {"window": "5"},
        False,
        {
            "recent_over_count": 4,
            "recent_sample_size": 5,
            "recent_rate": 0.8,
            "loo_flag": True,
            "loo_rate_low": 0.75,
            "loo_rate_high": 1.0,
            **_LOO_BASELINE,
            "ot_reported": True,
            "ot_recent_games": 0,
            "ot_baseline_games": 0,
            "ot_recent_over_count": 4,
            "ot_recent_sample_size": 5,
            "ot_recent_rate": 0.8,
            "ot_baseline_over_count": 20,
            "ot_baseline_sample_size": 40,
            "ot_baseline_rate": 0.5,
            "ot_flag": False,
            "verdict": "fragile_loo",
        },
    ),
    "season": (
        {"window": "season"},
        True,
        {
            "recent_over_count": 20,
            "recent_sample_size": 40,
            "recent_rate": 0.5,
            "shared_games": 40,
            "same_games": True,
            "loo_flag": False,
            "loo_rate_low": 0.4872,
            "loo_rate_high": 0.5128,
            **_LOO_BASELINE,
            "ot_recent_rate": 0.4737,
            "ot_baseline_rate": 0.4737,
            "ot_flag": False,
            "verdict": "holds",
        },
    ),
}

#: Where each method output is served in the API's ``trend_stress`` member.
OUTPUT_PATHS: dict[str, str] = {
    "as_of": "as_of",
    "verdict": "verdict",
    "recent_over_count": "recent.over_count",
    "recent_sample_size": "recent.sample_size",
    "recent_rate": "recent.rate",
    "baseline_over_count": "baseline.over_count",
    "baseline_sample_size": "baseline.sample_size",
    "baseline_rate": "baseline.rate",
    "baseline_ci_low": "baseline.ci_low",
    "baseline_ci_high": "baseline.ci_high",
    "shared_games": "shared_games",
    "same_games": "same_games",
    "material_change": "material_change",
    "loo_flag": "leave_one_out.flag",
    "loo_rate_low": "leave_one_out.rate_low",
    "loo_rate_high": "leave_one_out.rate_high",
    "loo_baseline_rate_low": "leave_one_out.baseline_rate_low",
    "loo_baseline_rate_high": "leave_one_out.baseline_rate_high",
    "ot_reported": "overtime.reported",
    "ot_unknown_games": "overtime.unknown_games",
    "ot_recent_games": "overtime.recent_games",
    "ot_baseline_games": "overtime.baseline_games",
    "ot_recent_over_count": "overtime.recent.over_count",
    "ot_recent_sample_size": "overtime.recent.sample_size",
    "ot_recent_rate": "overtime.recent.rate",
    "ot_baseline_over_count": "overtime.baseline.over_count",
    "ot_baseline_sample_size": "overtime.baseline.sample_size",
    "ot_baseline_rate": "overtime.baseline.rate",
    "ot_flag": "overtime.flag",
}


def at_path(member: dict[str, Any], path: str) -> Any:
    node: Any = member
    for token in path.split("."):
        node = None if node is None else node.get(token)
    return node


# --------------------------------------------------------------- an independent oracle
def _ratio(hits: int, games: int) -> Fraction | None:
    return Fraction(hits, games) if games else None


def _sign(value: Fraction) -> int:
    return (value > 0) - (value < 0)


def material(r: Fraction, b: Fraction, r2: Fraction | None, b2: Fraction | None) -> bool:
    """The rule of ``docs/features/f10.md``, written out again with its constant 1/10."""
    if r2 is None:
        return True
    if abs(r2 - r) >= Fraction(1, 10):
        return True
    side = _sign(r - b)
    assert b2 is not None
    return side != 0 and _sign(r2 - b2) != side


def _tally(values: list[float], line: float) -> tuple[int, int]:
    rate = hit_rate(values, line, "over")
    return rate.hits, rate.sample_size


def brute_force_loo(
    log: list[list[Any]], window: str, split: str, opponent: str | None, line: float
) -> bool | None:
    """Drop every graded position of the baseline, one at a time, from each sample it is
    in (never refilling the window), and ask whether any drop is material."""
    tagged = [[*row, i] for i, row in enumerate(log)]
    recent = select_games(tagged, window, split, opponent)
    base = select_games(tagged, "season", split, opponent)
    h, n = _tally([row[3] for row in recent], line)
    big_h, big_n = _tally([row[3] for row in base], line)
    if n == 0:
        return None
    r, b = Fraction(h, n), Fraction(big_h, big_n)
    flags = []
    for dropped in base:
        if dropped[3] == line:
            continue
        h2, n2 = _tally([row[3] for row in recent if row[-1] != dropped[-1]], line)
        hb, nb = _tally([row[3] for row in base if row[-1] != dropped[-1]], line)
        flags.append(material(r, b, _ratio(h2, n2), _ratio(hb, nb)))
    return any(flags)


def expected_verdict(stress: dict[str, Any]) -> str:
    """The verdict table of ``prop.trend_stress`` from the served flags."""
    loo, ot = stress["leave_one_out"]["flag"], stress["overtime"]["flag"]
    if stress["recent"]["sample_size"] == 0:
        return "no_games"
    if loo and ot:
        return "fragile_both"
    if loo:
        return "fragile_loo"
    if ot:
        return "fragile_ot"
    return "holds" if stress["overtime"]["reported"] else "holds_ot_unknown"
