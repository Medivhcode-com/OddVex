"""Building one week of the Leak Report (F03).

Nothing is stored: each answer loads the user's bets of the week as they stand, reads
each single bet's leg from the P0.1 archive at placement (``archive.placement.leg_reads``)
and at its game's close (``archive.closing.close_reads``), and runs ``leak.week`` once on
those rows (P0.2). Every number of the answer is copied from that call's outputs; this
module does no arithmetic on prices or money. It reads no archive table itself.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..archive.closing import CloseRead, close_reads, latest_capture_at
from ..archive.placement import LegRead, books_of, is_structured, leg_reads, resolve_books
from ..config import Settings
from ..db import Bet, BetLeg
from ..provenance.collector import Provenance
from ..providers import SportsDataProvider
from ..schemas import PriceOut, SportsbookRef
from . import weeks
from .limits import MAX_BETS_PER_WEEK
from .schemas import (
    LeakBetOut,
    LeakBreakdownOut,
    LeakClvOut,
    LeakCostOut,
    LeakQuoteOut,
    LeakReasonOut,
    LeakResultsOut,
    LeakTypeOut,
    LeakWeekOut,
)

PAUSED_NOTE = (
    "The Leak Report is paused while Quiet Mode is on. Your bets, records and settings are "
    "still here."
)

_SETTINGS = {
    "bets_count": "bets_count",
    "max_bets": "max_bets",
    "min_interval_sample": "min_interval_sample",
    "max_gap_seconds": "max_gap_seconds",
}
_COST = ("priced", "not_priced", "at_or_better", "overpaid", "staked", "share", "share_low",
         "share_high", "interval_reason")  # fmt: skip
_RESULTS = ("settled", "pending", "without_amount", "sample", "staked", "profit", "roi",
            "roi_low", "roi_high", "interval_reason")  # fmt: skip
_CLV = ("sample", "beat_close", "average", "low", "high", "interval_reason", "pending_close",
        "not_priced")  # fmt: skip
_TYPE = ("bets", "settled", "sample", "staked", "profit", "roi", "roi_low", "roi_high")

#: Each bound path of ``LeakWeekOut`` and the ``leak.week`` output that holds it.
HEADLINE_BINDINGS: dict[str, str] = {
    **_SETTINGS,
    "cost.status": "status",
    **{f"cost.{name}": f"cost_{name}" for name in _COST},
    "cost.reasons[*].reason": "cost_reasons",
    "cost.reasons[*].count": "cost_reason_counts",
    **{f"results.{name}": f"results_{name}" for name in _RESULTS},
    "clv.status": "status",
    **{f"clv.{name}": f"clv_{name}" for name in _CLV},
    "clv.reasons[*].reason": "clv_reasons",
    "clv.reasons[*].count": "clv_reason_counts",
}

#: Each bound path of ``LeakBreakdownOut`` and the ``leak.week`` output that holds it.
BREAKDOWN_BINDINGS: dict[str, str] = {
    **_SETTINGS,
    "bets_status": "status",
    "by_bet_type[*].key": "type_keys",
    **{f"by_bet_type[*].{name}": f"type_{name}" for name in _TYPE},
    "by_bet_type[*].interval_reason": "type_interval_reasons",
    "bets[*].bet_id": "bet_ids",
    "bets[*].cost_reason": "bet_cost_reasons",
    "bets[*].clv_reason": "bet_clv_reasons",
    "bets[*].stake": "bet_stakes",
    "bets[*].your_price": "bet_your_prices",
    "bets[*].best.price": "bet_best_prices",
    "bets[*].best.sportsbook.key": "bet_best_book_keys",
    "bets[*].best_overall.price": "bet_best_overall_prices",
    "bets[*].best_overall.sportsbook.key": "bet_best_overall_book_keys",
    "bets[*].overpaid": "bet_overpaid",
    "bets[*].close.price": "bet_close_prices",
    "bets[*].close.sportsbook.key": "bet_close_book_keys",
    "bets[*].clv": "bet_clvs",
}


@dataclass(frozen=True, slots=True)
class Week:
    """The week asked for, as the route decided it (the server's navigation)."""

    monday: date
    now: datetime
    previous_week: str | None

    @property
    def label(self) -> str:
        return weeks.label(self.monday)

    @property
    def bounds(self) -> tuple[datetime, datetime]:
        return weeks.bounds(self.monday)

    def fields(self, data_mode: str) -> dict[str, Any]:
        starts_at, ends_at = self.bounds
        current = weeks.weeks_back(self.monday, self.now) == 0
        return {
            "week": self.label,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "complete": self.now >= ends_at,
            "as_of": self.now,
            "previous_week": self.previous_week,
            "next_week": None if current else weeks.label(self.monday + timedelta(days=7)),
            "data_mode": data_mode,
        }


def paused(week: Week, data_mode: str, breakdown: bool) -> LeakWeekOut | LeakBreakdownOut:
    """The answer for a suppressed viewer: the week fields and a note, no figure. Reads
    nothing."""
    fields = {**week.fields(data_mode), "suppressed": True, "note": PAUSED_NOTE}
    if breakdown:
        return LeakBreakdownOut(**fields)
    return LeakWeekOut(**fields)


@dataclass(frozen=True, slots=True)
class BetRow:
    id: str
    bet_type: str
    status: str
    result: str | None
    stake: Any
    profit: Any
    odds_decimal: Any
    placed_at: datetime


def load_week(
    db: Session, user_id: str, starts_at: datetime, ends_at: datetime, limit: int
) -> tuple[list[BetRow], dict[str, list[BetLeg]]]:
    """The user's bets placed in ``[starts_at, ends_at)`` as plain columns, in placement
    order, and, only when there are at most :data:`MAX_BETS_PER_WEEK` of them, their legs
    in position order. Both decisions use the rows of the first query."""
    rows = [
        BetRow(*row)
        for row in db.execute(
            select(
                Bet.id,
                Bet.bet_type,
                Bet.status,
                Bet.result,
                Bet.stake,
                Bet.profit,
                Bet.odds_decimal,
                Bet.placed_at,
            )
            .where(Bet.user_id == user_id, Bet.placed_at >= starts_at, Bet.placed_at < ends_at)
            .order_by(Bet.placed_at, Bet.id)
            .limit(limit)
        )
    ]
    legs: dict[str, list[BetLeg]] = {row.id: [] for row in rows}
    if rows and len(rows) <= MAX_BETS_PER_WEEK:
        for leg in db.scalars(
            select(BetLeg)
            .where(BetLeg.bet_id.in_(list(legs)))
            .order_by(BetLeg.bet_id, BetLeg.position)
        ):
            legs[leg.bet_id].append(leg)
    return rows, legs


def _single(row: BetRow, legs: Sequence[BetLeg]) -> str | None:
    """Why a bet gets no cost or CLV read (``not_a_single``, ``void``), or None."""
    if row.bet_type != "straight" or len(legs) != 1:
        return "not_a_single"
    if row.result == "void":
        return "void"
    return None


def _moment(read: LegRead) -> dict[str, Any] | None:
    if read.coverage_reason is not None:
        return None
    return {"quotes": read.quotes, "clock": read.clock}


@dataclass(slots=True)
class _Read:
    """What the archive gave for one bet."""

    placement: LegRead | None = None
    close: LegRead | None = None
    placement_reason: str | None = None
    close_reason: str | None = None


def _not_final(placed_at: datetime, now: datetime, latest: datetime | None) -> str | None:
    """Why the archive cannot yet answer for the moment ``placed_at``, or None.

    ``placed_in_future``: the recorded time is later than the request's clock (a bet
    entered ahead of time, or an import with a clock ahead of ours). ``awaiting_capture``:
    no capture taken after it is in the archive yet, so one still running, or the next,
    may be taken at or before it and change the price at placement
    (``closing.latest_capture_at``). Either way no read is made, so a figure, once given,
    is never changed by a later capture."""
    if placed_at > now:
        return "placed_in_future"
    if latest is None or latest <= placed_at:
        return "awaiting_capture"
    return None


def _reads(
    db: Session,
    provider: SportsDataProvider,
    settings: Settings,
    rows: Sequence[BetRow],
    legs: Mapping[str, Sequence[BetLeg]],
    keys: Sequence[str],
    now: datetime,
) -> dict[str, _Read]:
    book_ids, sportsbooks = books_of(provider, keys)
    found: dict[str, _Read] = {}
    by_event: dict[str, list[BetLeg]] = {}
    latest = latest_capture_at(db, provider.name)
    for row in rows:
        read = _Read()
        found[row.id] = read
        reason = _single(row, legs[row.id])
        if reason is not None:
            read.placement_reason = read.close_reason = reason
            continue
        leg = legs[row.id][0]
        if not is_structured(leg):
            read.placement_reason = read.close_reason = "leg_not_structured"
            continue
        waiting = _not_final(row.placed_at, now, latest)
        if waiting == "placed_in_future":
            # Not even the close is compared with a time that has not happened yet.
            read.placement_reason = read.close_reason = waiting
            continue
        if waiting is not None:
            read.placement_reason = waiting
        else:
            read.placement = leg_reads(db, provider, settings, [leg], keys, row.placed_at)[0]
            read.placement_reason = read.placement.coverage_reason
        assert leg.event_id is not None
        by_event.setdefault(leg.event_id, []).append(leg)
    closes: dict[str, CloseRead] = close_reads(
        db, provider, settings, by_event, book_ids, sportsbooks
    )
    for row in rows:
        read = found[row.id]
        if read.close_reason is not None:
            continue
        leg = legs[row.id][0]
        assert leg.event_id is not None
        close = closes[leg.event_id]
        if close.closing.status != "closed" or close.closing.at is None:
            read.close_reason = close.closing.status
        elif row.placed_at >= close.closing.at:
            read.close_reason = "placed_after_close"
        else:
            read.close = close.legs[leg.id]
            read.close_reason = read.close.coverage_reason
    return found


def _bet_input(row: BetRow, legs: Sequence[BetLeg], read: _Read | None) -> dict[str, Any]:
    """One element of ``leak.week``'s ``bets``: the bet's recorded values and, for a
    single bet, the archive rows it was read from."""
    single = read is not None and read.placement_reason not in ("not_a_single", "void")
    leg = legs[0] if single else None
    return {
        "id": row.id,
        "bet_type": row.bet_type,
        "status": row.status,
        "result": row.result,
        "stake": str(row.stake),
        "profit": None if row.profit is None else str(row.profit),
        "price": str(row.odds_decimal),
        "placement_reason": None if read is None else read.placement_reason,
        "close_reason": None if read is None else read.close_reason,
        "leg": None
        if leg is None
        else {
            "market": leg.market,
            "outcome_key": leg.outcome_key,
            "line": float(leg.line) if leg.line is not None else None,
        },
        "placement": None if read is None or read.placement is None else _moment(read.placement),
        "close": None if read is None or read.close is None else _moment(read.close),
    }


def _reasons(reasons: list[str] | None, counts: list[int] | None) -> list[LeakReasonOut] | None:
    if reasons is None or counts is None:
        return None
    return [
        LeakReasonOut(reason=reason, count=count)
        for reason, count in zip(reasons, counts, strict=True)
    ]


def _section(out: Mapping[str, Any], prefix: str, names: Sequence[str]) -> dict[str, Any]:
    return {name: out[f"{prefix}_{name}"] for name in names}


def build(
    db: Session,
    provider: SportsDataProvider,
    settings: Settings,
    user_id: str,
    week: Week,
    prov: Provenance,
    breakdown: bool,
) -> LeakWeekOut | LeakBreakdownOut:
    """One week's answer, every figure from one ``leak.week`` call."""
    starts_at, ends_at = week.bounds
    rows, legs = load_week(db, user_id, starts_at, ends_at, settings.max_bets_per_user)
    keys, source = resolve_books(db, provider, user_id, None)
    book_ids, sportsbooks = books_of(provider, keys)
    reads = (
        _reads(db, provider, settings, rows, legs, keys, week.now)
        if len(rows) <= MAX_BETS_PER_WEEK
        else {}
    )
    carrier = prov.carrier()
    out = carrier.calc(
        "leak.week",
        bets=[_bet_input(row, legs[row.id], reads.get(row.id)) for row in rows],
        book_ids=book_ids,
        sportsbooks=sportsbooks,
        max_bets=MAX_BETS_PER_WEEK,
        max_gap_seconds=settings.snapshot_max_gap_seconds,
        bind=BREAKDOWN_BINDINGS if breakdown else HEADLINE_BINDINGS,
    )
    fields: dict[str, Any] = {
        **week.fields(provider.data_mode),
        "suppressed": False,
        "books": keys,
        "books_source": source,
        **{name: out[output] for name, output in _SETTINGS.items()},
    }
    if breakdown:
        return carrier.seal(
            LeakBreakdownOut(
                **fields,
                bets_status=out["status"],
                by_bet_type=_types(out),
                bets=_bets(out, provider, rows, legs, reads, sportsbooks),
            )
        )
    status = out["status"]
    return carrier.seal(
        LeakWeekOut(
            **fields,
            placement_pruning_possible=pruning_possible(week, settings),
            cost=LeakCostOut(
                status=status,
                **_section(out, "cost", _COST),
                reasons=_reasons(out["cost_reasons"], out["cost_reason_counts"]),
            ),
            results=LeakResultsOut(**_section(out, "results", _RESULTS)),
            clv=LeakClvOut(
                status=status,
                **_section(out, "clv", _CLV),
                reasons=_reasons(out["clv_reasons"], out["clv_reason_counts"]),
            ),
        )
    )


def pruning_possible(week: Week, settings: Settings) -> bool:
    """Whether the retention prune may already have reduced captures that a bet of the
    week is priced from. The prune reduces a game once its last capture is
    ``snapshot_retention_days`` old; the earliest capture a bet of the week can be priced
    from is ``snapshot_max_gap_seconds`` before the week starts. (A prune made while the
    retention was longer can reach further; this follows the setting in force.)"""
    starts_at, _ = week.bounds
    reach = timedelta(days=settings.snapshot_retention_days) - timedelta(
        seconds=settings.snapshot_max_gap_seconds
    )
    return week.now - starts_at > reach


def _types(out: Mapping[str, Any]) -> list[LeakTypeOut]:
    columns = [out[f"type_{name}"] for name in _TYPE]
    return [
        LeakTypeOut(key=key, **dict(zip(_TYPE, values, strict=True)), interval_reason=reason)
        for key, reason, *values in zip(
            out["type_keys"], out["type_interval_reasons"], *columns, strict=True
        )
    ]


def _bets(
    out: Mapping[str, Any],
    provider: SportsDataProvider,
    rows: Sequence[BetRow],
    legs: Mapping[str, Sequence[BetLeg]],
    reads: Mapping[str, _Read],
    sportsbooks: Sequence[Sequence[str]],
) -> list[LeakBetOut]:
    refs = {b.key: SportsbookRef(key=b.key, name=b.name) for b in provider.list_sportsbooks()}
    ids = {key: book_id for book_id, key in sportsbooks}
    by_id = {row.id: row for row in rows}

    def quote(read: LegRead | None, price: Any, key: str | None) -> LeakQuoteOut | None:
        if key is None or read is None:
            return None
        return LeakQuoteOut(
            price=PriceOut(**price),
            sportsbook=refs.get(key) or SportsbookRef(key=key, name=key),
            captured_at=read.served[ids.get(key, key)][0],
        )

    found = []
    for i, bet_id in enumerate(out["bet_ids"]):
        row = by_id[bet_id]
        first = legs[bet_id][0] if legs[bet_id] else None
        read = reads.get(bet_id, _Read())
        found.append(
            LeakBetOut(
                bet_id=bet_id,
                placed_at=row.placed_at,
                bet_type=row.bet_type,
                selection=None if first is None else first.selection,
                event_label=None if first is None else first.event_label,
                market=None if first is None else first.market,
                status=row.status,
                result=row.result,
                stake=out["bet_stakes"][i],
                your_price=PriceOut(**out["bet_your_prices"][i]),
                best=quote(read.placement, out["bet_best_prices"][i], out["bet_best_book_keys"][i]),
                best_overall=quote(
                    read.placement,
                    out["bet_best_overall_prices"][i],
                    out["bet_best_overall_book_keys"][i],
                ),
                overpaid=out["bet_overpaid"][i],
                cost_reason=out["bet_cost_reasons"][i],
                close=quote(read.close, out["bet_close_prices"][i], out["bet_close_book_keys"][i]),
                clv=out["bet_clvs"][i],
                clv_reason=out["bet_clv_reasons"][i],
            )
        )
    return found


__all__ = [
    "BREAKDOWN_BINDINGS",
    "HEADLINE_BINDINGS",
    "PAUSED_NOTE",
    "Week",
    "build",
    "load_week",
    "paused",
]
