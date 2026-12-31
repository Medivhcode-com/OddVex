"""Results by tag (F15): ROI with a 95% interval and average CLV per tag. Pure, no I/O.

Inputs, as calculation provenance records them (P0.2):

* ``lines``: one line per settled bet that carries at least one tag, sorted by bet id:
  ``[bet_id, result, stake, profit, clv, [tag positions]]``; ``stake`` and ``profit`` the
  stored decimal text (``profit`` may be null), ``clv`` the bet's CLV from
  ``tracker.bet_clv`` (``clv_method``) or null, each position an index into ``tags``;
* ``tags``: the tag ids, in the order of the answer's rows.

Each line of a tag falls in exactly one class, decided in this order: ``void`` (result
void: out of every money figure, whatever profit it carries), ``unpriced`` (no profit
recorded, or a stake of 0.00), ``counted`` (the rest). Money figures are shown only from
:data:`MIN_SETTLED_BETS` counted lines; the average CLV has its own sample (settled lines
with a CLV, void included, as the analytics count it) against the same constant.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from . import tracker as stats
from .errors import QuantError
from .ev import roi

#: Below this many counted bets a tag's money figures are null and its status says so.
#: Changing it changes what the method computes: a new version.
MIN_SETTLED_BETS = 30

ROW_OUTPUTS = (
    "tag_id",
    "settled",
    "counted",
    "unpriced",
    "status",
    "staked",
    "profit",
    "roi",
    "interval_status",
    "roi_low",
    "roi_high",
    "clv_sample",
    "clv_status",
    "avg_clv",
)
OUTPUTS = ("min_settled_bets", *(f"tags[*].{name}" for name in ROW_OUTPUTS))

_ID, _RESULT, _STAKE, _PROFIT, _CLV, _POSITIONS = range(6)


def _round(value: float | None, places: int = 6) -> float | None:
    # The rounding of the summary's and the analytics' rows (``tracker_bets._round``).
    return round(value, places) if value is not None else None


def _row(tag_id: str, lines: list[Sequence[Any]]) -> dict[str, Any]:
    counted: list[Sequence[Any]] = []
    unpriced = 0
    for line in lines:
        if line[_RESULT] == "void":
            continue
        if line[_PROFIT] is None or Decimal(line[_STAKE]) == 0:
            unpriced += 1
        else:
            counted.append(line)
    clvs = [line[_CLV] for line in lines if line[_CLV] is not None]
    row: dict[str, Any] = {
        "tag_id": tag_id,
        "settled": len(lines),
        "counted": len(counted),
        "unpriced": unpriced,
        "status": "not_enough_data",
        "staked": None,
        "profit": None,
        "roi": None,
        "interval_status": None,
        "roi_low": None,
        "roi_high": None,
        "clv_sample": len(clvs),
        "clv_status": "not_enough_data",
        "avg_clv": None,
    }
    if len(counted) >= MIN_SETTLED_BETS:
        stakes = [Decimal(line[_STAKE]) for line in counted]
        profits = [Decimal(line[_PROFIT]) for line in counted]
        staked = sum(stakes, Decimal(0))
        total = sum(profits, Decimal(0))
        interval = stats.roi_interval_95(stakes, profits)
        spread = interval.low is not None and interval.high is not None
        row.update(
            status="ok",
            staked=float(staked),
            profit=float(total),
            roi=_round(roi(total, staked)),
            interval_status="ok" if spread else "no_spread",
            roi_low=_round(float(interval.low)) if interval.low is not None else None,
            roi_high=_round(float(interval.high)) if interval.high is not None else None,
        )
    if len(clvs) >= MIN_SETTLED_BETS:
        average = stats.mean(clvs)
        row.update(clv_status="ok", avg_clv=_round(float(average)) if average is not None else None)
    return row


def tag_results(
    lines: Sequence[Sequence[Any]], tags: Sequence[str], clv_method: str
) -> dict[str, Any]:
    """``tracker.tag_results``: per tag (in the order of ``tags``), its settled, counted and
    unpriced lines; from :data:`MIN_SETTLED_BETS` counted lines its stake, profit, ROI and a
    95% interval for ROI (``tracker.roi_interval_95``); from as many lines with a CLV, the
    average CLV. ``clv_method`` names the method that produced each line's CLV."""
    by_tag: list[list[Sequence[Any]]] = [[] for _ in tags]
    for line in lines:
        positions = line[_POSITIONS]
        if not positions or len(set(positions)) != len(positions):
            raise QuantError("each line names its tags once")
        for position in positions:
            if not isinstance(position, int) or not 0 <= position < len(tags):
                raise QuantError("a line names a tag that is not given")
            by_tag[position].append(line)
    rows = [_row(tag_id, group) for tag_id, group in zip(tags, by_tag, strict=True)]
    out: dict[str, Any] = {"min_settled_bets": MIN_SETTLED_BETS}
    for name in ROW_OUTPUTS:
        out[f"tags[*].{name}"] = [row[name] for row in rows]
    return out
