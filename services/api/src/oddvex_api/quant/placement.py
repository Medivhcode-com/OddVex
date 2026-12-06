"""The best price for one structured leg at one moment, from plain archive data (F03).

``placement_best`` is the decision P0.1's placement prices make for a captured leg, written
once over the plain inputs that calculation provenance records (``quant.market``'s
``quotes`` and ``clock``): the best open, non-stale, fully priced price overall and at the
user's books (``market.best_quote``, the function ``Board.best_price`` calls), and, when
the user's books have none, why. The placement-prices route and the Leak Report both call
it, so their best prices are one computation. Pure: no clock, no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .market import Clock, Quote, best_quote, rows_of
from .odds import price_formats

#: Reasons a captured leg has no best price at the user's books. ``stale_quotes``: open,
#: fully priced quotes for the outcome existed, but every one was stale at that moment.
QUOTE_REASONS = ("none_at_your_books", "books_unknown", "stale_quotes", "no_usable_quote")


def _stale_only(
    quotes: Sequence[Quote], clock: Clock, market: str, outcome_key: str, line: float | None
) -> bool:
    """Whether open, fully priced quotes for the outcome (on the leg's line) existed but
    every one was stale. Asked only when no usable quote was found."""
    for row in rows_of(quotes, clock):
        if row.status != "open" or len(row.prices) < 2:
            continue
        quoted = any(
            key == outcome_key and (market == "moneyline" or quoted_line == line)
            for key, quoted_line, _ in row.outcomes
        )
        if quoted and row.stale:
            return True
    return False


def _best(
    found: tuple[Decimal, str, float | None] | None, keys: dict[str, str]
) -> dict[str, Any] | None:
    if found is None:
        return None
    price, book_id, line = found
    return {
        "price": price,
        "book_id": book_id,
        "book_key": keys.get(book_id, book_id),
        "line": line,
    }


def placement_best(
    quotes: Sequence[Quote],
    clock: Clock,
    book_ids: Sequence[str],
    sportsbooks: Sequence[Sequence[str]],
    market: str,
    outcome_key: str,
    line: float | None,
) -> dict[str, Any]:
    """The best price of one outcome among ``quotes`` judged at ``clock``.

    ``book_ids`` are the provider sportsbook ids of the user's books (empty: unknown);
    ``sportsbooks`` maps provider ids to sportsbook keys (``[[id, key], ...]``); a book
    missing from it is labelled with its id. For spread and total only books quoting
    ``line`` for the outcome are compared. Returns ``status`` (``priced`` when the user's
    books have a usable price), ``reason`` (one of :data:`QUOTE_REASONS`, or None when
    priced), ``your_books_reason`` (``books_unknown`` or ``none_at_your_books`` when that is
    why, else None), and ``best_overall`` and ``best`` (each ``{price, book_id, book_key,
    line}`` or None).
    """
    keys = {str(pair[0]): str(pair[1]) for pair in sportsbooks}
    market_line = None if market == "moneyline" else line
    overall = best_quote(quotes, clock, market, outcome_key, market_line, None)
    yours = (
        best_quote(quotes, clock, market, outcome_key, market_line, list(book_ids))
        if book_ids
        else None
    )
    unknown = None if book_ids else "books_unknown"
    if yours is not None:
        status, reason, your_books_reason = "priced", None, None
    elif overall is not None:
        why = "none_at_your_books" if book_ids else "books_unknown"
        status, reason, your_books_reason = "cannot_price", why, why
    elif _stale_only(quotes, clock, market, outcome_key, market_line):
        status, reason, your_books_reason = "cannot_price", "stale_quotes", unknown
    else:
        status, reason, your_books_reason = "cannot_price", "no_usable_quote", unknown
    return {
        "status": status,
        "reason": reason,
        "your_books_reason": your_books_reason,
        "best_overall": _best(overall, keys),
        "best": _best(yours, keys),
    }


#: How a quote-level reason is named at the moment it was judged.
AT_PLACEMENT = {"stale_quotes": "stale_at_placement"}

PLACEMENT_PRICES_OUTPUTS = (
    "statuses",
    "reasons",
    "your_books_reasons",
    "lines",
    "your_prices",
    "best_overall_prices",
    "best_overall_book_keys",
    "best_overall_lines",
    "best_prices",
    "best_book_keys",
    "best_lines",
)


def checked_read(
    coverage_reason: str | None, quotes: Any, clock: Any, what: str
) -> tuple[Sequence[Quote], Clock] | None:
    """The quotes and clock of a read, or None when the read gave a coverage reason
    instead. A read is one or the other: anything else is a builder that disagrees with
    itself, and the calculation refuses it."""
    if coverage_reason is None:
        if quotes is None or clock is None:
            raise ValueError(f"{what}: no reason and no quotes")
        return quotes, clock
    if quotes is not None or clock is not None:
        raise ValueError(f"{what}: a reason and quotes")
    return None


def _price(best: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if best is None else price_formats(best["price"])


def placement_prices(
    legs: Sequence[dict[str, Any]], book_ids: Sequence[str], sportsbooks: Sequence[Sequence[str]]
) -> dict[str, Any]:
    """``archive.placement_prices``: per leg, in leg order, the best price overall and at
    the user's books at placement (:func:`placement_best`), or why it cannot be priced.

    Each leg is ``{market, outcome_key, line, price, coverage_reason, quotes, clock}``:
    ``price`` is the leg's recorded decimal price as text; ``coverage_reason`` is the
    archive's reason when the leg was not read (``leg_not_structured`` or a coverage
    status), and then ``quotes`` and ``clock`` are null."""
    out: dict[str, list[Any]] = {name: [] for name in PLACEMENT_PRICES_OUTPUTS}
    for index, leg in enumerate(legs):
        read = checked_read(leg["coverage_reason"], leg["quotes"], leg["clock"], f"leg {index}")
        if read is None:
            found: dict[str, Any] = {
                "status": "cannot_price",
                "reason": leg["coverage_reason"],
                "your_books_reason": None if book_ids else "books_unknown",
                "best_overall": None,
                "best": None,
            }
        else:
            quotes, clock = read
            found = placement_best(
                quotes, clock, book_ids, sportsbooks, leg["market"], leg["outcome_key"], leg["line"]
            )
        overall, best = found["best_overall"], found["best"]
        out["statuses"].append(found["status"])
        out["reasons"].append(AT_PLACEMENT.get(found["reason"], found["reason"]))
        out["your_books_reasons"].append(found["your_books_reason"])
        out["lines"].append(leg["line"])
        out["your_prices"].append(price_formats(Decimal(leg["price"])))
        out["best_overall_prices"].append(_price(overall))
        out["best_overall_book_keys"].append(None if overall is None else overall["book_key"])
        out["best_overall_lines"].append(None if overall is None else overall["line"])
        out["best_prices"].append(_price(best))
        out["best_book_keys"].append(None if best is None else best["book_key"])
        out["best_lines"].append(None if best is None else best["line"])
    return out


__all__ = [
    "AT_PLACEMENT",
    "PLACEMENT_PRICES_OUTPUTS",
    "QUOTE_REASONS",
    "checked_read",
    "placement_best",
    "placement_prices",
]
