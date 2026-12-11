"""F10: the explanation of a trend stress test shows each game's overtime marker as
recorded, and its texts never call a past rate a chance."""

from __future__ import annotations

from oddvex_api.explain import presenters, texts
from oddvex_api.provenance import registry

_KEY = ("prop.trend_stress", 1)


def test_the_trend_log_shows_a_missing_overtime_marker_as_not_reported() -> None:
    """A game without a marker is never shown as a game without overtime."""
    rows, more = presenters.INPUTS["trend_log"].rows(
        [
            ["evt_1", True, "Team A", 3, None],
            ["evt_2", False, "Team B", 1, True],
            ["evt_3", True, "Team C", 2, False],
        ],
        {},
    )
    assert rows == [
        ("evt_1", "home against Team A: 3; past regulation: not reported"),
        ("evt_2", "away against Team B: 1; past regulation: yes"),
        ("evt_3", "home against Team C: 2; past regulation: no"),
    ]
    assert more == 0


def test_trend_stress_rates_are_never_called_a_chance() -> None:
    """Constitution 2.4: a past hit rate is never a probability of a future outcome."""
    outputs = registry.REGISTRY[_KEY].outputs
    rates = [name for name in outputs if name.endswith("_rate") or "_rate_" in name]
    assert len(rates) == 8
    for name in rates:
        assert "not the chance" in " ".join(texts.OUTPUTS[_KEY][name].summary), name


def test_the_interval_around_the_baseline_is_never_called_a_forecast() -> None:
    outputs = registry.REGISTRY[_KEY].outputs
    bounds = [name for name in outputs if "_ci_" in name]
    assert bounds == ["baseline_ci_low", "baseline_ci_high"]
    for name in bounds:
        assert "not a forecast" in " ".join(texts.OUTPUTS[_KEY][name].summary), name
