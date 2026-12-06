"""Reading a matched leg's quotes and building the priced answer (F01).

:func:`read_quotes` is the only code in this package that reads quotes, and it takes a
:class:`~.matcher.Match` by type, so an unmatched leg cannot be priced. The builders
obtain every number through ``carrier.calc`` (P0.2): ``check.leg`` for a leg whose quotes
were read, ``check.unpriced_leg`` for any other leg, ``check.slip`` for a parlay. They do
no arithmetic of their own.

On the archive path the quotes are read inside P0.1's retry loop, and the carriers are
built only once the view says the rows it read were all there together
(``ArchiveView.settled``): a reading thrown away records nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..board import Board
from ..provenance import codecs
from ..provenance.collector import Provenance
from ..providers import Event
from ..schemas import PriceOut
from .matcher import Match, Resolved
from .reasons import combined_reason_text, reason_text
from .schemas import (
    BookPriceOut,
    CheckedLegOut,
    CombinedFairOut,
    CombinedOut,
    FairOut,
    LegMatchOut,
)

#: Where each output of ``check.leg`` and ``check.unpriced_leg`` goes in a leg.
LEG_BIND = {
    "match.line": "line",
    "match.outcome_key": "outcome_key",
    "offered": "offered",
    "fair.probability": "fair_probability",
    "fair.books_used": "books_used",
    "fair.price": "fair_price",
    "best_overall.price": "best_price",
    "best_overall.line": "best_line",
    "best_overall.sportsbook.key": "best_book_key",
    "best_at_your_books.price": "your_best_price",
    "best_at_your_books.line": "your_best_line",
    "best_at_your_books.sportsbook.key": "your_best_book_key",
    "cost_per_100": "cost_per_100",
    "stale_after_seconds": "stale_after_seconds",
}
#: Where each output of ``check.slip`` goes in the combined price.
SLIP_BIND = {
    "legs_counted": "legs_counted",
    "fair.probability": "fair_probability",
    "fair.price": "fair_price",
    "fair.min_books_used": "min_books_used",
    "fair.as_of": "as_of",
    "offered": "offered",
    "cost_per_100": "cost_per_100",
}


@dataclass(frozen=True)
class Quoted:
    """What was read for one matched leg: the method inputs, and when the archive
    captured them (``None`` on the current board)."""

    quotes: list[list[Any]]
    clock: dict[str, Any]
    captured_at: datetime | None


def read_quotes(match: Match, event: Event, board: Board) -> Quoted:
    """The quotes of the matched market and the clock that judges them: the request's
    board on the current path, ``board_at(view, coverage)`` on the archive path."""
    return Quoted(
        codecs.quotes(board.provider.get_odds(match.event_id, match.market)),
        board.clock(event),
        None,
    )


def _match_out(match: Match | None) -> LegMatchOut | None:
    if match is None:
        return None
    return LegMatchOut(
        event_id=match.event_id,
        league=match.league,
        event_label=match.event_label,
        start_time=match.start_time,
        market=match.market,  # type: ignore[arg-type]
        outcome_key=match.outcome_key,  # type: ignore[arg-type]
        line=match.line,
        selection=match.selection,
    )


def _price(value: Any) -> PriceOut | None:
    return None if value is None else PriceOut(**value)


def _book(board: Board, book: Any, line: Any, price: Any) -> BookPriceOut | None:
    if price is None:
        return None
    return BookPriceOut(sportsbook=board.book_ref(book), line=line, price=PriceOut(**price))


def build_leg(
    prov: Provenance,
    board: Board,
    as_of: datetime,
    item: Resolved,
    quoted: Quoted | None,
    books: Sequence[str],
) -> CheckedLegOut:
    """One leg's answer. ``quoted`` is given only for a matched leg whose quotes were read;
    then ``check.leg`` prices it. Every other leg goes through ``check.unpriced_leg`` and
    keeps the reason it already has."""
    carrier = prov.carrier(as_of=as_of)
    match = item.match
    offered = item.leg.offered
    if quoted is not None and match is not None:
        out = carrier.calc(
            "check.leg",
            quotes=quoted.quotes,
            clock=quoted.clock,
            books=list(books),
            market=match.market,
            outcome_key=match.outcome_key,
            line=match.line,
            offered=offered,
            bind=LEG_BIND,
        )
        reason = out["reason"]
    else:
        out = carrier.calc(
            "check.unpriced_leg",
            offered=offered,
            outcome_key=match.outcome_key if match is not None else None,
            line=match.line if match is not None else None,
            bind=LEG_BIND,
        )
        reason = item.reason
    fair = (
        None
        if out["fair_probability"] is None
        else FairOut(
            probability=out["fair_probability"],
            books_used=out["books_used"],
            price=PriceOut(**out["fair_price"]),
        )
    )
    leg = CheckedLegOut(
        position=item.leg.position,
        text=item.leg.text,
        status=out["status"],
        reason=reason,
        reason_text=reason_text(reason),
        match=_match_out(match),
        offered=_price(out["offered"]),
        fair=fair,
        best_overall=_book(board, out["best_book_key"], out["best_line"], out["best_price"]),
        best_at_your_books=_book(
            board, out["your_best_book_key"], out["your_best_line"], out["your_best_price"]
        ),
        your_books_reason=out["your_books_reason"],
        cost_per_100=out["cost_per_100"],
        cost_reason=out["cost_reason"],
        as_of=as_of,
        captured_at=quoted.captured_at if quoted is not None else None,
        stale_after_seconds=out["stale_after_seconds"],
    )
    return carrier.seal(leg)


def slip_entry(item: Resolved, quoted: Quoted | None, books: Sequence[str]) -> dict[str, Any]:
    """One leg as ``check.slip`` takes it: with its quotes when they were read, and the time
    the archive captured them when it did (the time the leg's own caption shows)."""
    match = item.match
    entry: dict[str, Any] = {
        "event_id": match.event_id if match is not None else None,
        "games": sorted(item.games),
        "offered": item.leg.offered,
    }
    if quoted is not None and match is not None:
        entry.update(
            quotes=quoted.quotes,
            clock=quoted.clock,
            books=list(books),
            market=match.market,
            outcome_key=match.outcome_key,
            line=match.line,
        )
        if quoted.captured_at is not None:
            entry["captured_at"] = codecs.iso(quoted.captured_at)
    return entry


def build_combined(
    prov: Provenance,
    as_of: datetime,
    entries: list[dict[str, Any]],
    offered_total: int | None,
    offered_rule: str,
    stated_legs: int | None,
    parlay_stated: bool,
) -> CombinedOut | None:
    """The parlay's combined price, or ``None`` when ``check.slip`` gives no status (a single
    leg on a slip that does not say it is a parlay)."""
    carrier = prov.carrier(as_of=as_of)
    out = carrier.calc(
        "check.slip",
        legs=entries,
        clock={"now": codecs.iso(as_of)},
        offered_total=offered_total,
        offered_rule=offered_rule,
        stated_legs=stated_legs,
        parlay_stated=parlay_stated,
        bind=SLIP_BIND,
    )
    if out["status"] is None:
        return None
    combined = CombinedOut(
        status=out["status"],
        reason=out["reason"],
        reason_text=combined_reason_text(out["reason"]),
        legs_counted=out["legs_counted"],
        fair=(
            None
            if out["fair_probability"] is None
            else CombinedFairOut(
                probability=out["fair_probability"],
                price=PriceOut(**out["fair_price"]),
                min_books_used=out["min_books_used"],
                as_of=out["as_of"],
            )
        ),
        offered=_price(out["offered"]),
        offered_source=out["offered_source"],
        cost_per_100=out["cost_per_100"],
        cost_reason=out["cost_reason"],
    )
    return carrier.seal(combined)
