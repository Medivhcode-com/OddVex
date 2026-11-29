"""Bet tracker numbers over plain stored values (moved from ``bets/service.py``,
``bets/analytics.py`` and ``sync/service.py``).

Inputs are plain JSON data, as calculation provenance records them (P0.2); decimals are the
stored column values as text:

* ``bet``: ``{"stake", "price", "price_source", "status", "result", "legs": [[position,
  price, closing_price, line, result], ...]}``; it never carries the stored payout or
  profit, which reach a calculation only from the record that produced them;
* ``pricing`` / ``settlement``: the inputs of a stored computation, as written to its row;
* ``facts``: ``[[id, status, result, sport, sportsbook, bet_type, stake, profit, price,
  placed_at, settled_at, market_key, clv], ...]``, one line per bet in load order.

Pure: no clock, no I/O.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import tracker as stats
from .clv import closing_line_value
from .errors import QuantError
from .ev import money, payout, profit, roi
from .odds import price_formats
from .parlay import ParlayLeg, settle_bet, settle_parlay

ODDS_QUANTUM = Decimal("0.000001")
#: Shortest and longest price the ``ODDS`` column holds that is still a price (above 1).
MIN_STORED_ODDS = Decimal("1.000001")
MAX_STORED_ODDS = Decimal("9999999999.999999")

type Facts = Sequence[Sequence[Any]]


def _d(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def shown_odds(value: Decimal | float | str) -> Decimal:
    """A stored price as it is read back: the nearest price the column can validly hold.
    Every price written through the storage checks is returned unchanged; a row from before
    them is read as :data:`MIN_STORED_ODDS` or :data:`MAX_STORED_ODDS`."""
    price = value if isinstance(value, Decimal) else Decimal(str(value))
    if not price.is_finite():
        return MAX_STORED_ODDS if price > 0 else MIN_STORED_ODDS
    return min(max(price, MIN_STORED_ODDS), MAX_STORED_ODDS)


def clv_fraction(taken: Decimal, closing: Decimal) -> float | None:
    """CLV as a fraction (6 places), or ``None`` when one of the two is not a price that
    could be recorded or the calculation refuses it."""
    if taken > MAX_STORED_ODDS or closing > MAX_STORED_ODDS:
        return None
    try:
        return round(closing_line_value(taken, closing).clv_percent / 100, 6)
    except QuantError:
        return None


def _shown(text: str | None) -> dict[str, Any] | None:
    return None if text is None else price_formats(shown_odds(Decimal(text)))


# ------------------------------------------------------------ per bet
def entered(bet: dict[str, Any]) -> dict[str, Any]:
    """``tracker.entered``: the numbers the user (or the sync provider) entered, shown."""
    legs = bet["legs"]
    return {
        "stake": float(Decimal(bet["stake"])),
        "leg_positions": [leg[0] for leg in legs],
        "leg_lines": [float(Decimal(leg[3])) if leg[3] is not None else None for leg in legs],
        "leg_prices": [_shown(leg[1]) for leg in legs],
        "leg_closing_prices": [_shown(leg[2]) for leg in legs],
    }


def parlay_price(pricing: dict[str, Any]) -> dict[str, Any]:
    """``tracker.parlay_price`` (stored): the product of the leg prices, rounded half up to
    the price column (6 places). Refuses a product the column could never hold."""
    product = Decimal(1)
    for leg in pricing["legs"]:
        product *= Decimal(leg)
    if not product.is_finite() or product > MAX_STORED_ODDS + 1:
        raise QuantError(
            "The combined price of the legs is too long to record", code="odds_out_of_range"
        )
    return {"odds_decimal": str(product.quantize(ODDS_QUANTUM, rounding=ROUND_HALF_UP))}


def shown_price(price: str) -> dict[str, Any]:
    """``tracker.shown_price``: the bet's price in the four notations, and decimal odds to 4
    places."""
    odds = shown_odds(Decimal(price))
    return {"price": price_formats(odds), "decimal4": round(float(odds), 4)}


def potential(bet: dict[str, Any], price: str) -> dict[str, Any]:
    """``tracker.potential``: payout and profit if the bet wins at its price, to the cent;
    0 when the stake is not above 0."""
    stake = Decimal(bet["stake"])
    odds = shown_odds(Decimal(price))
    if stake <= 0:
        return {"payout": 0.0, "profit": 0.0}
    return {"payout": float(payout(stake, odds)), "profit": float(profit(stake, odds))}


def unsettled(bet: dict[str, Any]) -> dict[str, Any]:
    """``tracker.unsettled``: no payout or profit is recorded for the bet (it is pending, or
    was imported settled without an amount)."""
    return {"payout": None, "profit": None}


def _settled(result: str, amount: Decimal, gain: Decimal) -> dict[str, Any]:
    return {"result": result, "payout": str(amount), "profit": str(gain)}


def settle_single(settlement: dict[str, Any]) -> dict[str, Any]:
    """``tracker.settle_single`` (stored): payout and profit of a bet at its own price for a
    result (won, lost, push, void, half won, half lost, or a cash-out amount), to the cent."""
    done = settle_bet(
        Decimal(settlement["stake"]),
        Decimal(settlement["price"]),
        settlement["result"],
        _d(settlement["cashout_amount"]),
    )
    return _settled(done.result, done.payout, done.profit)


def settle_parlay_legs(settlement: dict[str, Any]) -> dict[str, Any]:
    """``tracker.settle_parlay`` (stored): result, payout and profit of a parlay priced from
    its legs, from each leg's price and result (pushed and void legs drop out), paid on the
    unrounded product, to the cent."""
    done = settle_parlay(
        Decimal(settlement["stake"]),
        [
            ParlayLeg(decimal_odds=Decimal(price), result=result)
            for price, result in settlement["legs"]
        ],
    )
    return _settled(done.result, done.payout, done.profit)


def imported_settlement(settlement: dict[str, Any]) -> dict[str, Any]:
    """``tracker.imported_settlement`` (stored): the sync provider's result and amount
    returned, the amount to the cent, and the profit as that amount less the stake."""
    amount = money(Decimal(settlement["payout"]))
    return _settled(settlement["result"], amount, money(amount - Decimal(settlement["stake"])))


def shown_money(payout: str, profit: str) -> dict[str, Any]:
    """``tracker.shown_money``: the stored payout and profit, shown as numbers."""
    return {"payout": float(Decimal(payout)), "profit": float(Decimal(profit))}


def _product_clv(legs: Sequence[Sequence[Any]]) -> float | None:
    if not legs or any(leg[2] is None for leg in legs):
        return None
    taken = Decimal(1)
    closing = Decimal(1)
    for leg in legs:
        taken *= Decimal(leg[1])
        closing *= Decimal(leg[2])
    return clv_fraction(taken, closing)


def bet_clv(bet: dict[str, Any]) -> dict[str, Any]:
    """``tracker.bet_clv``: price-based CLV of the whole bet, the product of the leg prices
    over the product of their closing prices, less 1 (6 places); null unless every leg has
    a closing price."""
    return {"clv": _product_clv(bet["legs"])}


def leg_clv(bet: dict[str, Any]) -> dict[str, Any]:
    """``tracker.leg_clv``: each leg's price over its closing price, less 1 (6 places)."""
    return {
        "clvs": [
            clv_fraction(Decimal(leg[1]), Decimal(leg[2])) if leg[2] is not None else None
            for leg in bet["legs"]
        ]
    }


# ------------------------------------------------------------ aggregates
(
    _ID,
    _STATUS,
    _RESULT,
    _SPORT,
    _BOOK,
    _TYPE,
    _STAKE,
    _PROFIT,
    _PRICE,
    _PLACED,
    _SETTLED,
    _MARKET,
    _CLV,
) = range(13)


def _profit(fact: Sequence[Any]) -> Decimal:
    return Decimal(fact[_PROFIT]) if fact[_PROFIT] is not None else Decimal(0)


def _round(value: float | None, places: int = 6) -> float | None:
    return round(value, places) if value is not None else None


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _group_rows(prefix: str, groups: dict[str, list[Sequence[Any]]], out: dict[str, Any]) -> None:
    rows = []
    for key, bets in groups.items():
        staked = sum((Decimal(b[_STAKE]) for b in bets if b[_RESULT] != "void"), Decimal(0))
        total = sum((_profit(b) for b in bets), Decimal(0))
        rows.append((key, len(bets), float(staked), float(total), _round(roi(total, staked))))
    rows.sort(key=lambda r: (-r[1], r[0]))
    for index, name in enumerate(("key", "bets", "staked", "profit", "roi")):
        out[f"{prefix}[*].{name}"] = [row[index] for row in rows]


SUMMARY_GROUPS = ("by_sport", "by_market", "by_sportsbook", "by_bet_type")
_SUMMARY_FIELD = {
    "by_sport": _SPORT,
    "by_market": _MARKET,
    "by_sportsbook": _BOOK,
    "by_bet_type": _TYPE,
}


def summary(facts: Facts, clv_method: str) -> dict[str, Any]:
    """``tracker.summary``: totals over settled bets (void bets out of staked), the mean CLV
    over every bet with one, breakdowns by sport, market, sportsbook and bet type (most bets
    first), and cumulative profit by settlement date (UTC). ``clv_method`` names the method
    that produced each fact's CLV."""
    settled = [f for f in facts if f[_STATUS] == "settled"]
    pending = [f for f in facts if f[_STATUS] == "pending"]
    staked = sum((Decimal(f[_STAKE]) for f in settled if f[_RESULT] != "void"), Decimal(0))
    total = sum((_profit(f) for f in settled), Decimal(0))
    clvs = [f[_CLV] for f in facts if f[_CLV] is not None]
    out: dict[str, Any] = {
        "totals.staked": float(staked),
        "totals.profit": float(total),
        "totals.roi": _round(roi(total, staked)),
        "totals.wins": sum(1 for f in settled if _profit(f) > 0),
        "totals.losses": sum(1 for f in settled if _profit(f) < 0),
        "totals.pushes": sum(1 for f in settled if _profit(f) == 0),
        "totals.pending_count": len(pending),
        "totals.pending_exposure": float(sum((Decimal(f[_STAKE]) for f in pending), Decimal(0))),
        "totals.avg_clv": _round(sum(clvs) / len(clvs)) if clvs else None,
        "totals.clv_sample": len(clvs),
        "totals.settled_count": len(settled),
    }
    for prefix in SUMMARY_GROUPS:
        groups: dict[str, list[Sequence[Any]]] = defaultdict(list)
        for fact in settled:
            groups[fact[_SUMMARY_FIELD[prefix]]].append(fact)
        _group_rows(prefix, groups, out)
    daily: dict[date, Decimal] = defaultdict(Decimal)
    for fact in settled:
        daily[_time(fact[_SETTLED] or fact[_PLACED]).date()] += _profit(fact)
    running = Decimal(0)
    dates, cumulative = [], []
    for day in sorted(daily):
        running += daily[day]
        dates.append(day.isoformat())
        cumulative.append(float(running))
    out["timeline[*].date"] = dates
    out["timeline[*].cumulative_profit"] = cumulative
    return out


SUMMARY_OUTPUTS = (
    *(
        f"totals.{name}"
        for name in (
            "staked",
            "profit",
            "roi",
            "wins",
            "losses",
            "pushes",
            "pending_count",
            "pending_exposure",
            "avg_clv",
            "clv_sample",
            "settled_count",
        )
    ),
    *(
        f"{prefix}[*].{name}"
        for prefix in SUMMARY_GROUPS
        for name in ("key", "bets", "staked", "profit", "roi")
    ),
    "timeline[*].date",
    "timeline[*].cumulative_profit",
)

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
ANALYTICS_GROUPS = ("by_odds_band", "by_weekday", "by_month")


def _settled_when(fact: Sequence[Any]) -> datetime:
    return _time(fact[_SETTLED] or fact[_PLACED]).astimezone(UTC)


def _month_key(fact: Sequence[Any]) -> str:
    when = _settled_when(fact)
    return f"{when.year:04d}-{when.month:02d}"


def _analytics_rows(
    prefix: str,
    groups: dict[str, list[Sequence[Any]]],
    labels: Sequence[tuple[str, str]],
    out: dict[str, Any],
) -> None:
    columns: dict[str, list[Any]] = {
        name: [] for name in ("key", "label", "bets", "staked", "profit", "roi", "win_rate")
    }
    for key, label in labels:
        bets = groups[key]
        staked = sum((Decimal(b[_STAKE]) for b in bets if b[_RESULT] != "void"), Decimal(0))
        total = sum((_profit(b) for b in bets), Decimal(0))
        wins = sum(1 for b in bets if _profit(b) > 0)
        losses = sum(1 for b in bets if _profit(b) < 0)
        for name, value in (
            ("key", key),
            ("label", label),
            ("bets", len(bets)),
            ("staked", float(staked)),
            ("profit", float(total)),
            ("roi", _round(roi(total, staked))),
            ("win_rate", _round(stats.win_rate(wins, losses))),
        ):
            columns[name].append(value)
    for name, values in columns.items():
        out[f"{prefix}[*].{name}"] = values


def analytics(facts: Facts) -> dict[str, Any]:
    """``tracker.analytics``: over settled bets only (void bets out of staked, average stake
    and average odds), groups by American-odds band, UTC weekday placed and UTC month
    settled; streaks in settlement order; average stake (to the cent) and average odds; CLV
    sample, mean and share above 0 with buckets; stake buckets."""
    settled = sorted(
        (f for f in facts if f[_STATUS] == "settled"),
        key=lambda f: (_settled_when(f), _time(f[_PLACED]), f[_ID]),
    )
    counted = [f for f in settled if f[_RESULT] != "void"]
    out: dict[str, Any] = {"settled_count": len(settled)}

    def grouped(prefix: str, key_of: Any, labels: Sequence[tuple[str, str]]) -> None:
        groups: dict[str, list[Sequence[Any]]] = {key: [] for key, _ in labels}
        for fact in settled:
            groups[key_of(fact)].append(fact)
        _analytics_rows(prefix, groups, labels, out)

    grouped("by_odds_band", lambda f: stats.odds_band(Decimal(f[_PRICE])), stats.ODDS_BANDS)
    grouped(
        "by_weekday",
        lambda f: _WEEKDAYS[_time(f[_PLACED]).astimezone(UTC).weekday()],
        [(day, day.capitalize()) for day in _WEEKDAYS],
    )
    months = sorted({_month_key(f) for f in settled})
    grouped(
        "by_month", _month_key, [(key, f"{_MONTHS[int(key[5:]) - 1]} {key[:4]}") for key in months]
    )
    runs = stats.streaks([_profit(f) for f in settled])
    average_stake = stats.mean([Decimal(f[_STAKE]) for f in counted])
    average_odds = stats.mean([Decimal(f[_PRICE]) for f in counted])
    clvs = [f[_CLV] for f in settled if f[_CLV] is not None]
    clv_counts = [0] * len(stats.CLV_BUCKETS)
    for value in clvs:
        clv_counts[stats.bucket_index(value, stats.CLV_BOUNDS)] += 1
    average_clv = stats.mean(clvs)
    stake_groups: list[list[Sequence[Any]]] = [[] for _ in stats.STAKE_BUCKETS]
    for fact in counted:
        stake_groups[stats.bucket_index(Decimal(fact[_STAKE]), stats.STAKE_BOUNDS)].append(fact)
    out.update(
        {
            "longest_win_streak": runs.longest_win,
            "longest_loss_streak": runs.longest_loss,
            "current_streak.kind": runs.current_kind,
            "current_streak.length": runs.current_length,
            "average_stake": float(money(average_stake)) if average_stake is not None else None,
            "average_odds": price_formats(average_odds) if average_odds is not None else None,
            "clv.sample": len(clvs),
            "clv.average": _round(float(average_clv)) if average_clv is not None else None,
            "clv.share_beating_close": _round(sum(1 for v in clvs if v > 0) / len(clvs))
            if clvs
            else None,
            "clv.buckets[*].key": [key for key, _ in stats.CLV_BUCKETS],
            "clv.buckets[*].label": [label for _, label in stats.CLV_BUCKETS],
            "clv.buckets[*].count": clv_counts,
            "stake_distribution[*].key": [key for key, _ in stats.STAKE_BUCKETS],
            "stake_distribution[*].label": [label for _, label in stats.STAKE_BUCKETS],
            "stake_distribution[*].bets": [len(group) for group in stake_groups],
            "stake_distribution[*].staked": [
                float(sum((Decimal(f[_STAKE]) for f in group), Decimal(0)))
                for group in stake_groups
            ],
        }
    )
    return out


ANALYTICS_OUTPUTS = (
    "settled_count",
    *(
        f"{prefix}[*].{name}"
        for prefix in ANALYTICS_GROUPS
        for name in ("key", "label", "bets", "staked", "profit", "roi", "win_rate")
    ),
    "longest_win_streak",
    "longest_loss_streak",
    "current_streak.kind",
    "current_streak.length",
    "average_stake",
    "average_odds",
    "clv.sample",
    "clv.average",
    "clv.share_beating_close",
    "clv.buckets[*].key",
    "clv.buckets[*].label",
    "clv.buckets[*].count",
    "stake_distribution[*].key",
    "stake_distribution[*].label",
    "stake_distribution[*].bets",
    "stake_distribution[*].staked",
)
