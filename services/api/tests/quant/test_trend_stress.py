"""F10: ``quant.props.trend_stress`` (``prop.trend_stress@1``) at quant level.

The seeded pattern of each league, the boundary cases of the "material" rule, the two
cases that pin "every game of the baseline" and "both samples", and properties against a
brute-force drop of every position of the baseline. No clock, no I/O.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from oddvex_api.quant import props
from oddvex_api.quant.props import TREND_MATERIAL_CHANGE, trend_stress

from ..trend_support import EXPECTED, brute_force_loo, pattern_rows

NOW = "2026-03-14T19:30:00Z"
CLOCK = {
    "now": NOW,
    "threshold_status": "upcoming",
    "stale_after_seconds": 900,
    "score_updated_at": None,
}
FRESH = "2026-03-14T19:29:00Z"
OUTPUTS = (
    "as_of",
    "line",
    "recent_over_count",
    "recent_sample_size",
    "recent_rate",
    "baseline_over_count",
    "baseline_sample_size",
    "baseline_rate",
    "baseline_ci_low",
    "baseline_ci_high",
    "shared_games",
    "same_games",
    "material_change",
    "loo_flag",
    "loo_rate_low",
    "loo_rate_high",
    "loo_baseline_rate_low",
    "loo_baseline_rate_high",
    "ot_reported",
    "ot_unknown_games",
    "ot_recent_games",
    "ot_baseline_games",
    "ot_recent_over_count",
    "ot_recent_sample_size",
    "ot_recent_rate",
    "ot_baseline_over_count",
    "ot_baseline_sample_size",
    "ot_baseline_rate",
    "ot_flag",
    "verdict",
)


def offers_at(line: float) -> list[list[Any]]:
    return [[book, "open", FRESH, line, -110, -110] for book in ("a", "b", "c", "d")]


def run(
    log: list[list[Any]],
    window: str,
    *,
    line: float | None = 24.5,
    split: str = "all",
    opponent: str | None = None,
) -> dict[str, Any]:
    offers = offers_at(line) if line is not None else []
    return trend_stress(offers, CLOCK, log, window, split, opponent)


def rows(record: str, *, older: str = "", overtime: str = "") -> list[list[Any]]:
    """A log from text, newest first: ``O`` over (30), ``U`` under (10), ``P`` push (24.5)
    against a line of 24.5; ``older`` follows the window's games. ``overtime`` marks each
    game: ``*`` past regulation, ``-`` not, ``?`` not reported (default ``-``)."""
    values = {"O": 30.0, "U": 10.0, "P": 24.5}
    games = record + older
    marks = overtime.ljust(len(games), "-")
    return [
        [f"e{i}", i % 2 == 0, "t_a", values[c], {"*": True, "-": False, "?": None}[marks[i]]]
        for i, c in enumerate(games)
    ]


# ------------------------------------------------- the "Done when" pattern, quant half
@pytest.mark.parametrize("name", list(EXPECTED))
@pytest.mark.parametrize(
    ("over", "under", "line"), [(26.0, 22.0, 24.5), (4.0, 1.0, 2.5), (1.0, 0.0, 0.5)]
)
def test_seeded_pattern(name: str, over: float, under: float, line: float) -> None:
    params, markers, expected = EXPECTED[name]
    out = run(pattern_rows(over, under, markers=markers), params["window"], line=line)
    assert tuple(out) == OUTPUTS
    assert {key: out[key] for key in expected} == expected
    assert out["line"] == line and out["as_of"] == NOW and out["material_change"] == 0.1


def test_threshold_is_a_module_constant_read_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Fraction(1, 10) == TREND_MATERIAL_CHANGE
    monkeypatch.setattr(props, "TREND_MATERIAL_CHANGE", Fraction(1, 4))
    out = run(pattern_rows(), "5")
    assert (out["loo_flag"], out["ot_flag"], out["verdict"]) == (False, False, "holds")
    assert out["material_change"] == 0.25


# ------------------------------------------------- the rule's boundaries
def test_exact_tenth_is_material_with_fractions() -> None:
    # 9 of 10: dropping the one miss gives 9/9, a change of exactly 1/10 (a float 1.0 - 0.9
    # is 0.0999...). The baseline is the window itself (no older games).
    out = run(rows("OOOOOOOOOU"), "10")
    assert out["recent_rate"] == 0.9 and out["loo_flag"] is True
    assert (out["loo_rate_low"], out["loo_rate_high"]) == (0.8889, 1.0)


def test_one_eleventh_is_not_material() -> None:
    # 10 of 11 in a window of 20: dropping the miss gives 10/10, a change of 1/11; the
    # recent rate equals the baseline throughout, so no side changes.
    out = run(rows("OOOOOOOOOOU"), "20")
    assert out["recent_sample_size"] == 11 and out["loo_flag"] is False
    assert out["verdict"] == "holds"


def test_trend_erased_by_a_recent_drop() -> None:
    # Recent 6/10 = 0.6 against a baseline 23/40 = 0.575. Dropping a recent hit: 5/9 =
    # 0.5556 against 22/39 = 0.5641: now below, the trend is erased (change only 0.044).
    out = run(rows("OOOOOOUUUU", older="O" * 17 + "U" * 13), "10")
    assert (out["recent_rate"], out["baseline_rate"]) == (0.6, 0.575)
    assert out["loo_flag"] is True and out["verdict"] == "fragile_loo"


def test_older_drop_alone_erases_the_trend() -> None:
    # (a): window 20, recent 12/20 = 0.6, baseline 12/21 (one older miss). Recent drops
    # keep the side; dropping the older miss leaves 0.6 against 12/20 = 0.6: level.
    out = run(rows("O" * 12 + "U" * 8, older="U"), "20")
    assert (out["recent_rate"], out["baseline_rate"]) == (0.6, 0.5714)
    assert out["loo_flag"] is True and out["verdict"] == "fragile_loo"
    assert (out["loo_rate_low"], out["loo_rate_high"]) == (0.5789, 0.6316)
    assert (out["loo_baseline_rate_low"], out["loo_baseline_rate_high"]) == (0.55, 0.6)


def test_a_dropped_game_leaves_both_samples() -> None:
    # (b): window 10, recent 6/10, baseline 15/27. Dropping a recent hit from both: 5/9 =
    # 0.5556 against 14/26 = 0.5385, same side. A build dropping it from the recent sample
    # only would compare 5/9 with 15/27 = 0.5556: level, and fire.
    out = run(rows("OOOOOOUUUU", older="O" * 9 + "U" * 8), "10")
    assert (out["recent_rate"], out["baseline_rate"]) == (0.6, 0.5556)
    assert out["loo_flag"] is False and out["verdict"] == "holds"
    assert (out["loo_rate_low"], out["loo_rate_high"]) == (0.5556, 0.6667)
    assert (out["loo_baseline_rate_low"], out["loo_baseline_rate_high"]) == (0.5385, 0.5769)


def test_no_graded_game() -> None:
    out = run([], "10")
    assert out["verdict"] == "no_games" and out["same_games"] is True
    assert out["loo_flag"] is None and out["ot_flag"] is None
    assert [out[k] for k in ("loo_rate_low", "loo_rate_high", "loo_baseline_rate_low")] == [
        None
    ] * 3
    assert (out["recent_rate"], out["baseline_rate"], out["baseline_ci_low"]) == (None, None, None)
    assert (out["ot_reported"], out["ot_recent_games"], out["ot_recent_rate"]) == (True, 0, None)


def test_one_graded_game() -> None:
    out = run(rows("O"), "5")
    assert out["loo_flag"] is True  # dropping it leaves no recent game
    assert (out["loo_rate_low"], out["loo_rate_high"]) == (None, None)
    assert (out["loo_baseline_rate_low"], out["loo_baseline_rate_high"]) == (None, None)


def test_pushes_are_left_out_of_samples_and_shared_games() -> None:
    out = run(rows("OPUOO", older="PU"), "5")
    assert (out["recent_over_count"], out["recent_sample_size"]) == (3, 4)
    assert (out["baseline_over_count"], out["baseline_sample_size"]) == (3, 5)
    assert out["shared_games"] == 4


def test_two_entries_of_one_event_are_two_games() -> None:
    log = rows("OUOOO")
    log[1][0] = log[0][0]
    out = run(log, "5")
    assert out["recent_sample_size"] == 5 and out["shared_games"] == 5


def test_no_offers_grades_on_the_season_median_line() -> None:
    out = run(pattern_rows(), "5", line=None)
    assert out["line"] == 24.5 and out["verdict"] == "fragile_both"


def test_overtime_not_reported_is_never_read_as_none() -> None:
    out = run(rows("OOOOO", older="UUUUU", overtime="-" * 7 + "?"), "5")
    assert out["ot_reported"] is False and out["ot_unknown_games"] == 1
    for key in OUTPUTS:
        if key.startswith("ot_") and key not in ("ot_reported", "ot_unknown_games"):
            assert out[key] is None, key
    assert out["verdict"] == "holds_ot_unknown"


def test_split_home() -> None:
    out = run(rows("OUOUOUOUOU"), "5", split="home")
    # Home games are the even positions, all over.
    assert (out["recent_over_count"], out["recent_sample_size"]) == (5, 5)
    assert out["baseline_sample_size"] == 5 and out["same_games"] is True


def test_games_past_regulation_leave_the_window_without_a_refill() -> None:
    # O* O* U U U | U: the window of 5 is 2 of 5. Without the two games past regulation it
    # is the three unders left (0 of 3); the older under does not move into the window.
    out = run(rows("OOUUU", older="U", overtime="**"), "5")
    assert (out["ot_recent_games"], out["ot_baseline_games"]) == (2, 2)
    assert (out["ot_recent_over_count"], out["ot_recent_sample_size"]) == (0, 3)
    assert out["ot_baseline_sample_size"] == 4 and out["ot_flag"] is True


def test_every_recent_game_past_regulation() -> None:
    # No recent game remains without them: material by rule 1.
    out = run(rows("OOOOO", older="U", overtime="*****"), "5")
    assert out["ot_recent_sample_size"] == 0 and out["ot_recent_rate"] is None
    assert out["ot_flag"] is True and out["verdict"] == "fragile_both"


# ------------------------------------------------- properties, against brute force
game = st.tuples(
    st.sampled_from([10.0, 24.5, 30.0]),
    st.booleans(),
    st.sampled_from(["t_a", "t_b"]),
    st.sampled_from([True, False, False, False, None]),
)


@settings(derandomize=True, max_examples=400, deadline=None)
@given(
    st.lists(game, max_size=30),
    st.sampled_from(["5", "10", "20", "season"]),
    st.sampled_from(["all", "home", "away", "vs_opponent"]),
)
def test_properties_against_brute_force(
    games: list[tuple[float, bool, str, bool | None]], window: str, split: str
) -> None:
    log = [[f"e{i}", home, team, value, ot] for i, (value, home, team, ot) in enumerate(games)]
    out = trend_stress(offers_at(24.5), CLOCK, log, window, split, "t_a")
    n, big_n = out["recent_sample_size"], out["baseline_sample_size"]
    assert out["shared_games"] == n
    assert (out["loo_flag"] is None) == (n == 0)
    assert out["loo_flag"] == brute_force_loo(log, window, split, "t_a", 24.5)
    if n > 1:
        assert out["loo_rate_low"] <= out["recent_rate"] <= out["loo_rate_high"]
    if big_n > 1 and n > 0:
        assert out["loo_baseline_rate_low"] <= out["baseline_rate"] <= out["loo_baseline_rate_high"]
    assert (out["ot_flag"] is None) == (not out["ot_reported"] or n == 0)
    expected_verdict = (
        "no_games"
        if n == 0
        else "fragile_both"
        if out["loo_flag"] and out["ot_flag"]
        else "fragile_loo"
        if out["loo_flag"]
        else "fragile_ot"
        if out["ot_flag"]
        else "holds_ot_unknown"
        if not out["ot_reported"]
        else "holds"
    )
    assert out["verdict"] == expected_verdict
    # The recent sample is the analyzer's hit rate on the same games.
    rate = props.player_hit_rate(
        offers_at(24.5), CLOCK, [row[:4] for row in log], window, split, "t_a"
    )
    assert (out["recent_over_count"], n, out["recent_rate"]) == (
        rate["over_count"],
        rate["sample_size"],
        rate["rate"],
    )
