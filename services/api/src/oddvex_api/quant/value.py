"""Best price against the no-vig consensus of the *other* books.

Pure functions. A "discrepancy" here only means one book's price is longer than the
average fair price implied by the other books at the same line. That average can be
wrong, so this is a description of prices, not a prediction.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .errors import QuantError
from .ev import EVResult, expected_value
from .novig import no_vig
from .odds import Number, validate_decimal_odds

#: Other books needed before a consensus is reported.
MIN_CONSENSUS_BOOKS = 2

#: The value screen lists an outcome whose unrounded edge is above this. A removal that
#: leaves no edge above it erases the comparison (F09). Both decisions go through
#: :func:`is_listed`, so they cannot drift apart. Changing it needs a new version of
#: ``value.consensus_stress``.
LISTED_EDGE_ABOVE = 0.0
#: Coverage is thin below this many consensus books (F09). Changing it needs a new version
#: of ``value.consensus_stress``.
STRESS_THIN_BELOW_BOOKS = 4


@dataclass(frozen=True, slots=True)
class BookQuote:
    """One book's decimal prices for every outcome of one market at one line."""

    book: str
    prices: Sequence[Number]


@dataclass(frozen=True, slots=True)
class ValueResult:
    #: The book offering the best price and that price.
    best_book: str
    best_price: Decimal
    #: Mean no-vig probability of the outcome over the other books.
    consensus_probability: float
    #: How many books that mean covers (the best book is never one of them).
    books_in_consensus: int
    #: EV of the best price if the consensus probability were the true probability.
    ev: EVResult


def consensus_probability(quotes: Sequence[BookQuote], outcome_index: int) -> float:
    """Mean multiplicative no-vig probability of one outcome over ``quotes``."""
    if not quotes:
        raise QuantError("a consensus needs at least one book", code="invalid_market")
    total = 0.0
    for quote in quotes:
        if not 0 <= outcome_index < len(quote.prices):
            raise QuantError(
                f"book {quote.book!r} has no outcome {outcome_index}", code="invalid_market"
            )
        total += no_vig(quote.prices).fair_probabilities[outcome_index]
    return total / len(quotes)


def best_price_vs_consensus(
    quotes: Sequence[BookQuote],
    outcome_index: int,
    min_other_books: int = MIN_CONSENSUS_BOOKS,
) -> ValueResult | None:
    """Compare the best price for one outcome with the consensus of the other books.

    ``quotes`` are the comparable books: open, fresh and on the same line. The best book
    is the one with the highest price for the outcome (the first one wins a tie). It is
    left out of the consensus, so its own price cannot pull the consensus towards
    itself. Returns ``None`` when fewer than ``min_other_books`` other books remain.
    """
    if min_other_books < 1:
        raise QuantError("min_other_books must be at least 1")
    if len({quote.book for quote in quotes}) != len(quotes):
        raise QuantError("each book can be quoted once per market", code="invalid_market")
    if len(quotes) < min_other_books + 1:
        return None
    best: BookQuote | None = None
    best_price = Decimal(0)
    for quote in quotes:
        if not 0 <= outcome_index < len(quote.prices):
            raise QuantError(
                f"book {quote.book!r} has no outcome {outcome_index}", code="invalid_market"
            )
        price = validate_decimal_odds(quote.prices[outcome_index])
        if best is None or price > best_price:
            best, best_price = quote, price
    assert best is not None
    others = [quote for quote in quotes if quote is not best]
    probability = consensus_probability(others, outcome_index)
    return ValueResult(
        best_book=best.book,
        best_price=best_price,
        consensus_probability=probability,
        books_in_consensus=len(others),
        ev=expected_value(probability, best_price),
    )


def is_listed(result: ValueResult | None) -> bool:
    """Whether the value screen lists this comparison: its unrounded edge is above
    :data:`LISTED_EDGE_ABOVE` (read at call time)."""
    return result is not None and result.ev.ev_per_unit > LISTED_EDGE_ABOVE


@dataclass(frozen=True, slots=True)
class Removal:
    """The comparison recomputed without one book of the group."""

    book: str
    #: ``best``: the book with the best price; ``consensus``: one of the consensus books.
    role: Literal["best", "consensus"]
    #: This book's own multiplicative no-vig probability of the outcome.
    no_vig_probability: float
    #: Without this book: the best book, the consensus and the edge; ``None`` when no
    #: comparison remains (fewer than ``min_other_books`` other books).
    best_book_without: str | None
    consensus_without: float | None
    edge_without: float | None
    #: Without this book the comparison would not be listed (:func:`is_listed`).
    erases: bool


@dataclass(frozen=True, slots=True)
class StressResult:
    #: Exactly ``best_price_vs_consensus(quotes, outcome_index, min_other_books)``.
    value: ValueResult
    #: One per book of the group, the best book included, in quote order.
    removals: tuple[Removal, ...]
    #: :data:`STRESS_THIN_BELOW_BOOKS`, read at call time.
    coverage_min_books: int
    thin_coverage: bool
    one_book_erases: bool
    fragile: bool


def consensus_stress(
    quotes: Sequence[BookQuote],
    outcome_index: int,
    min_other_books: int = MIN_CONSENSUS_BOOKS,
) -> StressResult | None:
    """The comparison of :func:`best_price_vs_consensus` and, for each book ``b`` of
    ``quotes``, the same comparison without ``b``. ``None`` exactly when there is no
    comparison.

    Removing a consensus book leaves the best book and price as they are (the best is a
    maximum and the first quote wins a tie), so its consensus is the mean of the other
    consensus books' precomputed no-vig probabilities, summed in quote order from ``0.0``
    and divided by their count: the same additions as :func:`consensus_probability`, so
    the same bits. Removing the best book compares the next-best price with the consensus
    of the books left, in one direct call. About ``3B`` no-vig calls for ``B`` consensus
    books (the row's own comparison included) instead of ``B**2``; a test checks every
    field against the direct definition.
    """
    value = best_price_vs_consensus(quotes, outcome_index, min_other_books)
    if value is None:
        return None
    fair = [no_vig(quote.prices).fair_probabilities[outcome_index] for quote in quotes]
    best_at = next(i for i, quote in enumerate(quotes) if quote.book == value.best_book)
    consensus_at = [i for i in range(len(quotes)) if i != best_at]
    removals: list[Removal] = []
    for i, quote in enumerate(quotes):
        without: ValueResult | None
        if i == best_at:
            without = best_price_vs_consensus(
                [q for j, q in enumerate(quotes) if j != i], outcome_index, min_other_books
            )
        elif len(consensus_at) - 1 < min_other_books:
            without = None
        else:
            total = 0.0
            for j in consensus_at:
                if j != i:
                    total += fair[j]
            probability = total / (len(consensus_at) - 1)
            without = ValueResult(
                best_book=value.best_book,
                best_price=value.best_price,
                consensus_probability=probability,
                books_in_consensus=len(consensus_at) - 1,
                ev=expected_value(probability, value.best_price),
            )
        removals.append(
            Removal(
                book=quote.book,
                role="best" if i == best_at else "consensus",
                no_vig_probability=fair[i],
                best_book_without=None if without is None else without.best_book,
                consensus_without=None if without is None else without.consensus_probability,
                edge_without=None if without is None else without.ev.ev_per_unit,
                erases=not is_listed(without),
            )
        )
    thin = value.books_in_consensus < STRESS_THIN_BELOW_BOOKS
    one_erases = any(removal.erases for removal in removals)
    return StressResult(
        value=value,
        removals=tuple(removals),
        coverage_min_books=STRESS_THIN_BELOW_BOOKS,
        thin_coverage=thin,
        one_book_erases=one_erases,
        fragile=thin or one_erases,
    )
