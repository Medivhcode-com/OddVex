"""The best price across the user's books at a stored bet's placement time.

For each leg, ``placement_prices`` answers either ``priced`` (the best open, non-stale
price overall and at the user's books, read from the archive as of ``placed_at`` and
decided by ``quant.placement.placement_best``, the function the live :class:`Board`'s
best price is made of) or ``cannot_price`` with a named reason. It never guesses:
an unstructured leg, an event the archive does not cover at ``placed_at``, quotes that
were stale then, or a price that existed only at books the user does not hold all say so
(hard rule 3).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from ..board import Board
from ..config import Settings
from ..db import Bet, BetLeg
from ..errors import ApiError
from ..profile.reader import profile_books
from ..provenance import codecs
from ..providers import SportsDataProvider
from ..quant.placement import AT_PLACEMENT, placement_best
from ..schemas import PriceOut, SportsbookRef, price_out
from ..textnorm import fold
from .schemas import ArchivedBestOut, LegPlacementPriceOut
from .service import coverage_out
from .view import READ_ATTEMPTS, ArchiveBusy, ArchiveView, board_at

if TYPE_CHECKING:
    from ..provenance.collector import Calc

CANNOT_PRICE_REASONS = (
    "leg_not_structured",
    "not_captured",
    "archive_gap",
    "archive_pruned",
    "stale_at_placement",
    "no_usable_quote",
    "none_at_your_books",
    "books_unknown",
)
#: Markets the archive can price; anything else is ``leg_not_structured``.
STRUCTURED_MARKETS = ("moneyline", "spread", "total")
#: Most sportsbooks the ``books`` parameter may list.
MAX_BOOKS = 20


def resolve_books(
    session: Session, provider: SportsDataProvider, user_id: str, books: str | None
) -> tuple[list[str], str]:
    """The user's books as provider sportsbook keys, and where they came from.

    1. The ``books`` query parameter: a comma list of at most 20 keys the provider has
       (422 ``unknown_sportsbook`` or ``too_many_books`` otherwise).
    2. The profile's books held (P0.4), when the ``profile_settings`` flag is on and the
       user has set any.
    3. The books of the user's own recorded bets, matched to a provider sportsbook by its
       folded key or name.
    4. None.
    """
    known = provider.list_sportsbooks()
    keys = [b.key for b in known]
    if books is not None and books.strip():
        wanted = list(dict.fromkeys(k.strip() for k in books.split(",") if k.strip()))
        if len(wanted) > MAX_BOOKS:
            raise ApiError(
                422,
                "too_many_books",
                f"At most {MAX_BOOKS} sportsbooks",
                details={"max": MAX_BOOKS},
            )
        unknown = [k for k in wanted if k not in keys]
        if unknown:
            raise ApiError(
                422,
                "unknown_sportsbook",
                "Unknown sportsbook key",
                details={"unknown": unknown[:MAX_BOOKS]},
            )
        return wanted, "query"
    held = profile_books(session, provider, user_id)
    if held:
        return held, "profile"
    by_fold: dict[str, str] = {}
    for book in known:
        by_fold.setdefault(fold(book.key), book.key)
        by_fold.setdefault(fold(book.name), book.key)
    stored = set(
        session.scalars(select(Bet.sportsbook_key).where(Bet.user_id == user_id).distinct())
    )
    found = {by_fold[s] for s in stored if s and s in by_fold}
    if found:
        return [k for k in keys if k in found], "bets"
    return [], "none"


def _structured(leg: BetLeg) -> bool:
    if not leg.event_id or not leg.outcome_key or leg.market not in STRUCTURED_MARKETS:
        return False
    return leg.market == "moneyline" or leg.line is not None


def is_structured(leg: BetLeg) -> bool:
    """Whether the archive can price ``leg``: an event, an outcome, a structured market
    and, for spread and total, a line. Anything else is ``leg_not_structured``."""
    return _structured(leg)


def structured_leg_condition() -> ColumnElement[bool]:
    """:func:`_structured` as a SQL condition on ``bet_legs`` (the prune anchors only
    legs the archive can price)."""
    return and_(
        BetLeg.event_id.is_not(None),
        BetLeg.outcome_key.is_not(None),
        BetLeg.market.in_(STRUCTURED_MARKETS),
        or_(BetLeg.market == "moneyline", BetLeg.line.is_not(None)),
    )


@dataclass(frozen=True, slots=True)
class LegRead:
    """One leg read from the archive at one moment: the placement-prices answer for it,
    and the plain inputs that answer was computed from (P0.2's ``quotes`` and ``clock``),
    so a calculation can be run again on exactly those rows (F03)."""

    #: Exactly what :func:`placement_prices` returns for the leg.
    answer: LegPlacementPriceOut
    #: ``codecs.quotes`` of the rows the answer came from; null unless captured.
    quotes: list[list[Any]] | None
    #: ``board.clock(event)`` on the same archive board; null unless captured.
    clock: dict[str, Any] | None
    #: ``leg_not_structured`` or the coverage status when the leg was not read.
    coverage_reason: str | None
    #: Sportsbook id -> (captured_at, last_updated) of the row served for it.
    served: dict[str, tuple[datetime, datetime | None]]


def books_of(
    provider: SportsDataProvider, books: Sequence[str]
) -> tuple[list[str], list[list[str]]]:
    """The user's books (sportsbook keys) as provider sportsbook ids, in the provider's
    order, and the ``[id, key]`` pair of every provider sportsbook: the calculations
    filter quotes by id and label them by key, and never assume the two are equal."""
    known = provider.list_sportsbooks()
    wanted = set(books)
    return [b.id for b in known if b.key in wanted], [[b.id, b.key] for b in known]


def _quote_out(
    board: Board, read: dict[str, tuple[datetime, datetime | None]], best: dict[str, Any]
) -> ArchivedBestOut:
    captured_at, last_updated = read[best["book_id"]]
    return ArchivedBestOut(
        price=price_out(best["price"]),
        sportsbook=board.book_ref(best["book_id"]),
        line=best["line"],
        captured_at=captured_at,
        last_updated=last_updated,
    )


def _leg_read(
    view: ArchiveView, leg: BetLeg, book_ids: Sequence[str], sportsbooks: Sequence[Sequence[str]]
) -> LegRead:
    line = float(leg.line) if leg.line is not None else None
    answer = LegPlacementPriceOut(
        leg_id=leg.id,
        position=leg.position,
        event_id=leg.event_id,
        market=leg.market,
        outcome_key=leg.outcome_key,
        line=line,
        your_price=price_out(leg.odds_decimal),
        status="cannot_price",
        your_books_reason=None if book_ids else "books_unknown",
    )
    if not _structured(leg):
        reason = "leg_not_structured"
        return LegRead(answer.model_copy(update={"reason": reason}), None, None, reason, {})
    assert leg.event_id is not None and leg.outcome_key is not None
    coverage = view.coverage(leg.event_id)
    answer = answer.model_copy(update={"coverage": coverage_out(coverage)})
    event = view.get_event(leg.event_id)
    if coverage.status != "captured" or event is None:
        reason = coverage.status
        return LegRead(answer.model_copy(update={"reason": reason}), None, None, reason, {})
    board = board_at(view, coverage)
    # One odds read: the recorded inputs are the rows the answer came from.
    quotes = codecs.quotes(view.get_odds(event.id, leg.market))
    clock = board.clock(event)
    served = {
        book: (row.captured_at, row.last_updated)
        for (event_id, market, book), row in view.served.items()
        if event_id == event.id and market == leg.market
    }
    found = placement_best(quotes, clock, book_ids, sportsbooks, leg.market, leg.outcome_key, line)
    update: dict[str, object] = {}
    if found["best_overall"] is not None:
        update["best_overall"] = _quote_out(board, served, found["best_overall"])
    if found["status"] == "priced":
        update.update(
            status="priced",
            best_at_your_books=_quote_out(board, served, found["best"]),
            your_books_reason=None,
        )
    else:
        update.update(
            reason=AT_PLACEMENT.get(found["reason"], found["reason"]),
            your_books_reason=found["your_books_reason"],
        )
    return LegRead(answer.model_copy(update=update), quotes, clock, None, served)


def leg_reads_once(
    view: ArchiveView,
    legs: Sequence[BetLeg],
    book_ids: Sequence[str],
    sportsbooks: Sequence[Sequence[str]],
) -> list[LegRead]:
    """Every leg read on one view, in order, without retrying: the caller asks
    ``view.settled()`` afterwards."""
    return [_leg_read(view, leg, book_ids, sportsbooks) for leg in legs]


def leg_reads(
    session: Session,
    provider: SportsDataProvider,
    settings: Settings,
    legs: Sequence[BetLeg],
    books: Sequence[str],
    as_of: datetime,
) -> list[LegRead]:
    """The legs read from the archive as of ``as_of``, built again on a new view when a
    prune changed the archive while they were being read (``ArchiveView.settled``);
    :class:`ArchiveBusy` after ``READ_ATTEMPTS``. ``books`` are sportsbook keys."""
    book_ids, sportsbooks = books_of(provider, books)
    for _ in range(READ_ATTEMPTS):
        view = ArchiveView(session, provider, as_of, settings)
        reads = leg_reads_once(view, legs, book_ids, sportsbooks)
        if view.settled():
            return reads
    raise ArchiveBusy("the prune kept changing the rows this read needs")


def placement_prices(
    session: Session,
    provider: SportsDataProvider,
    settings: Settings,
    bet: Bet,
    books: Sequence[str],
) -> list[LegPlacementPriceOut]:
    """One answer per leg of ``bet``, in leg order. ``books`` are provider sportsbook keys.
    Built again on a new view when a prune changed the archive while the legs were being
    read (``ArchiveView.settled``)."""
    return [
        r.answer for r in leg_reads(session, provider, settings, bet.legs, books, bet.placed_at)
    ]


def method_legs(legs: Sequence[BetLeg], reads: Sequence[LegRead]) -> list[dict[str, Any]]:
    """The ``legs`` input of ``archive.placement_prices``: each leg's recorded values and
    the rows it was read from."""
    return [
        {
            "market": leg.market,
            "outcome_key": leg.outcome_key,
            "line": float(leg.line) if leg.line is not None else None,
            "price": str(leg.odds_decimal),
            "coverage_reason": read.coverage_reason,
            "quotes": read.quotes,
            "clock": read.clock,
        }
        for leg, read in zip(legs, reads, strict=True)
    ]


def priced_answers(
    carrier: Calc,
    provider: SportsDataProvider,
    legs: Sequence[BetLeg],
    reads: Sequence[LegRead],
    books: Sequence[str],
) -> list[LegPlacementPriceOut]:
    """The legs of the placement-prices answer, every number and label taken from one
    ``archive.placement_prices`` call on the rows read (P0.2): with provenance the call
    is recorded and bound; without it the same call runs and nothing is recorded."""
    book_ids, sportsbooks = books_of(provider, books)
    out = carrier.calc(
        "archive.placement_prices",
        legs=method_legs(legs, reads),
        book_ids=book_ids,
        sportsbooks=sportsbooks,
        bind=PLACEMENT_BINDINGS,
    )
    refs = {b.key: SportsbookRef(key=b.key, name=b.name) for b in provider.list_sportsbooks()}
    ids = {key: book_id for book_id, key in sportsbooks}

    def quote(read: LegRead, price: Any, key: str | None, line: Any) -> ArchivedBestOut | None:
        if key is None:
            return None
        captured_at, last_updated = read.served[ids.get(key, key)]
        return ArchivedBestOut(
            price=PriceOut(**price),
            sportsbook=refs.get(key) or SportsbookRef(key=key, name=key),
            line=line,
            captured_at=captured_at,
            last_updated=last_updated,
        )

    answers = []
    for i, read in enumerate(reads):
        answers.append(
            read.answer.model_copy(
                update={
                    "line": out["lines"][i],
                    "your_price": PriceOut(**out["your_prices"][i]),
                    "status": out["statuses"][i],
                    "reason": out["reasons"][i],
                    "your_books_reason": out["your_books_reasons"][i],
                    "best_overall": quote(
                        read,
                        out["best_overall_prices"][i],
                        out["best_overall_book_keys"][i],
                        out["best_overall_lines"][i],
                    ),
                    "best_at_your_books": quote(
                        read, out["best_prices"][i], out["best_book_keys"][i], out["best_lines"][i]
                    ),
                }
            )
        )
    return answers


#: Each bound path of ``BetPlacementPricesOut`` and the output of
#: ``archive.placement_prices`` that holds it.
PLACEMENT_BINDINGS = {
    "legs[*].line": "lines",
    "legs[*].your_price": "your_prices",
    "legs[*].status": "statuses",
    "legs[*].reason": "reasons",
    "legs[*].your_books_reason": "your_books_reasons",
    "legs[*].best_overall.price": "best_overall_prices",
    "legs[*].best_overall.sportsbook.key": "best_overall_book_keys",
    "legs[*].best_overall.line": "best_overall_lines",
    "legs[*].best_at_your_books.price": "best_prices",
    "legs[*].best_at_your_books.sportsbook.key": "best_book_keys",
    "legs[*].best_at_your_books.line": "best_lines",
}


__all__ = [
    "CANNOT_PRICE_REASONS",
    "MAX_BOOKS",
    "PLACEMENT_BINDINGS",
    "STRUCTURED_MARKETS",
    "LegRead",
    "books_of",
    "is_structured",
    "leg_reads",
    "leg_reads_once",
    "method_legs",
    "placement_prices",
    "priced_answers",
    "resolve_books",
    "structured_leg_condition",
]
