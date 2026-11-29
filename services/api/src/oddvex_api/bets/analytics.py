"""Tracker analytics over a user's settled bets. Arithmetic comes from :mod:`..quant`."""

from __future__ import annotations

from collections.abc import Sequence

from ..db import Bet
from ..provenance.collector import NO_PROVENANCE, Provenance
from ..quant.tracker_bets import ANALYTICS_GROUPS, ANALYTICS_OUTPUTS
from ..schemas import PriceOut
from .schemas import (
    AnalyticsRowOut,
    BetAnalyticsOut,
    ClvAnalyticsOut,
    ClvBucketOut,
    CurrentStreakOut,
    StakeBucketOut,
)
from .service import BetFacts, fact_lines

#: Below this many settled bets the response carries ``sample_note``.
SMALL_SAMPLE = 30
ANALYTICS_NOTE = (
    "Computed from your settled bets only. Void bets are left out of staked, average "
    "stake and average odds. Win rate is wins divided by wins plus losses. Weekdays use "
    "the day the bet was placed and months the day it was settled, both in UTC. Past "
    "results do not predict future results."
)
#: Shown next to the streak numbers. Neutral on purpose: no praise for a winning run and
#: no suggestion that a losing run is about to end.
STREAK_NOTE = (
    "Streaks describe the order of past results only. A run of wins or losses says "
    "nothing about what happens next: each result is independent of the run before it."
)


def sample_note(settled_count: int) -> str | None:
    if settled_count >= SMALL_SAMPLE:
        return None
    noun = "bet" if settled_count == 1 else "bets"
    return (
        f"Small sample: {settled_count} settled {noun}. With fewer than {SMALL_SAMPLE}, "
        "these results are mostly noise and say little about anything but the bets "
        "themselves."
    )


#: Outputs of ``tracker.analytics`` that are bound paths of the response (the labels are not).
_BOUND = tuple(path for path in ANALYTICS_OUTPUTS if not path.endswith(".label"))


def _columns(
    out: dict[str, object], prefix: str, names: tuple[str, ...]
) -> list[dict[str, object]]:
    columns = [out[f"{prefix}[*].{name}"] for name in names]
    return [dict(zip(names, values, strict=True)) for values in zip(*columns, strict=True)]  # type: ignore[call-overload]


def analyze(bets: Sequence[Bet | BetFacts], prov: Provenance = NO_PROVENANCE) -> BetAnalyticsOut:
    """Analytics for ``bets`` (``tracker.analytics``). Anything that is not settled is
    ignored. Takes loaded bets or :class:`BetFacts`; the route passes ``load_bet_facts``.
    Prices are the ones ``BetFacts`` carries (read through ``storage.shown_odds``), so a row
    stored before the storage checks is banded as the shortest price there is.
    """
    c = prov.carrier()
    out = c.calc("tracker.analytics", facts=fact_lines(bets), bind={path: path for path in _BOUND})
    row_names = ("key", "label", "bets", "staked", "profit", "roi", "win_rate")
    groups = {
        prefix: [AnalyticsRowOut(**row) for row in _columns(out, prefix, row_names)]  # type: ignore[arg-type]
        for prefix in ANALYTICS_GROUPS
    }
    settled_count = int(out["settled_count"])  # type: ignore[call-overload]
    average_odds = out["average_odds"]
    return c.seal(
        BetAnalyticsOut(
            settled_count=settled_count,
            by_odds_band=groups["by_odds_band"],
            by_weekday=groups["by_weekday"],
            by_month=groups["by_month"],
            longest_win_streak=out["longest_win_streak"],  # type: ignore[arg-type]
            longest_loss_streak=out["longest_loss_streak"],  # type: ignore[arg-type]
            current_streak=CurrentStreakOut(
                kind=out["current_streak.kind"],  # type: ignore[arg-type]
                length=out["current_streak.length"],  # type: ignore[arg-type]
            ),
            streak_note=STREAK_NOTE,
            average_stake=out["average_stake"],  # type: ignore[arg-type]
            average_odds=PriceOut(**average_odds) if isinstance(average_odds, dict) else None,
            clv=ClvAnalyticsOut(
                sample=out["clv.sample"],  # type: ignore[arg-type]
                average=out["clv.average"],  # type: ignore[arg-type]
                share_beating_close=out["clv.share_beating_close"],  # type: ignore[arg-type]
                buckets=[
                    ClvBucketOut(**row)  # type: ignore[arg-type]
                    for row in _columns(out, "clv.buckets", ("key", "label", "count"))
                ],
            ),
            stake_distribution=[
                StakeBucketOut(**row)  # type: ignore[arg-type]
                for row in _columns(out, "stake_distribution", ("key", "label", "bets", "staked"))
            ],
            sample_note=sample_note(settled_count),
            note=ANALYTICS_NOTE,
        )
    )
