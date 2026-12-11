"""Odds comparison, consensus, value and line history over plain provider records.

Every input is plain JSON data, exactly as calculation provenance records it (P0.2):

* ``quotes``: ``[[sportsbook_id, provider_status, last_updated, [[outcome_key, line,
  american], ...]], ...]`` in provider order, every book included;
* ``clock``: ``{"now", "threshold_status", "stale_after_seconds", "score_updated_at"}``,
  times as ISO 8601 text;
* ``event``: ``{"status", "score": [home, away] or null}``;
* ``series``: ``[[sportsbook_id, outcome_key, [[timestamp, line, american], ...]], ...]``.

The functions here were moved out of ``board.py`` unchanged in what they compute: the
provider order of the quotes breaks ties (the first book wins) and fixes the order of the
float sums. Pure: no clock, no I/O.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from statistics import median
from typing import Any

from .novig import no_vig
from .odds import american_to_decimal, price_formats
from .value import BookQuote, best_price_vs_consensus, consensus_stress, is_listed

#: A quote whose timestamp is further in the future than this is stale (``providers.base``
#: holds the same value; a test keeps them equal).
MAX_CLOCK_SKEW_SECONDS = 60

type Quote = Sequence[Any]
type Clock = dict[str, Any]


def parse_time(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def api_status(provider_status: str) -> str:
    """Provider 'closed' (market no longer offered) is reported as 'unavailable'."""
    return provider_status if provider_status in ("open", "suspended") else "unavailable"


def is_stale(last_updated: str | None, clock: Clock) -> bool:
    """Whether a quote may not be compared or counted in a consensus: no timestamp, a
    timestamp more than :data:`MAX_CLOCK_SKEW_SECONDS` in the future, older than the stale
    threshold, or, for a live event, made before the score last changed."""
    updated = parse_time(last_updated)
    if updated is None:
        return True
    now = parse_time(clock["now"])
    assert now is not None
    age = (now - updated).total_seconds()
    if age < -MAX_CLOCK_SKEW_SECONDS or age > clock["stale_after_seconds"]:
        return True
    score_updated_at = parse_time(clock["score_updated_at"])
    return (
        clock["threshold_status"] == "live"
        and score_updated_at is not None
        and updated < score_updated_at
    )


def consensus_line(lines: Sequence[float]) -> float | None:
    """Most common line; ties go to the line nearest the median, then the lower one."""
    if not lines:
        return None
    counts = Counter(lines)
    top = max(counts.values())
    candidates = sorted(line for line, count in counts.items() if count == top)
    mid = median(lines)
    return min(candidates, key=lambda line: (abs(line - mid), line))


@dataclass(frozen=True, slots=True)
class Row:
    """One book's quote as judged: status, staleness and decimal price per outcome. A book
    reported unavailable has no prices (and so no outcomes in a response)."""

    index: int
    book: str
    status: str
    stale: bool
    outcomes: tuple[tuple[str, float | None, int], ...]
    prices: tuple[Decimal, ...]

    @property
    def first_line(self) -> float | None:
        return self.outcomes[0][1] if self.outcomes else None


def rows_of(quotes: Sequence[Quote], clock: Clock) -> list[Row]:
    rows = []
    for index, (book, provider_status, last_updated, outcomes) in enumerate(quotes):
        status = api_status(provider_status)
        stale = status != "unavailable" and is_stale(last_updated, clock)
        prices = (
            ()
            if status == "unavailable"
            else tuple(american_to_decimal(american) for _, _, american in outcomes)
        )
        rows.append(
            Row(index, book, status, stale, tuple((k, ln, a) for k, ln, a in outcomes), prices)
        )
    return rows


def usable(rows: Sequence[Row]) -> list[Row]:
    """Quotes that count for best price and consensus: open, not stale, fully priced."""
    return [r for r in rows if r.status == "open" and not r.stale and len(r.prices) >= 2]


def market_line(rows: Sequence[Row], market: str) -> float | None:
    """The consensus line of the usable quotes (home line for spread, points for total)."""
    if market == "moneyline":
        return None
    return consensus_line([r.first_line for r in usable(rows) if r.first_line is not None])


def comparable(rows: Sequence[Row], market: str) -> list[Row]:
    """Usable quotes on the consensus line (all usable quotes for moneyline)."""
    found = usable(rows)
    if market == "moneyline":
        return found
    line = market_line(rows, market)
    return [r for r in found if r.first_line == line]


def best_of(rows: Sequence[Row]) -> dict[str, tuple[Decimal, str, float | None]]:
    """Highest price per outcome key among ``rows``; the first book wins a tie."""
    best: dict[str, tuple[Decimal, str, float | None]] = {}
    for row in rows:
        for (key, line, _), price in zip(row.outcomes, row.prices, strict=True):
            if key not in best or price > best[key][0]:
                best[key] = (price, row.book, line)
    return best


def comparable_books(quotes: Sequence[Quote], clock: Clock, market: str) -> list[int]:
    """Indices (provider order) of the quotes compared for best price and consensus."""
    return [r.index for r in comparable(rows_of(quotes, clock), market)]


def best_quote(
    quotes: Sequence[Quote],
    clock: Clock,
    market: str,
    outcome_key: str,
    line: float | None = None,
    books: Sequence[str] | None = None,
) -> tuple[Decimal, str, float | None] | None:
    """Best usable price for one outcome. For spread and total only books quoting ``line``
    for the outcome are compared; ``books`` keeps only those sportsbook ids."""
    found = usable(rows_of(quotes, clock))
    if books is not None:
        found = [r for r in found if r.book in books]
    if market != "moneyline":
        found = [
            r for r in found if any(k == outcome_key and ln == line for k, ln, _ in r.outcomes)
        ]
    return best_of(found).get(outcome_key)


def consensus_outcome_line(
    quotes: Sequence[Quote], clock: Clock, market: str, outcome_key: str
) -> float | None:
    """The consensus line as quoted for ``outcome_key`` (the away spread is the home spread
    negated); ``None`` for moneyline or when no usable book quotes the market."""
    if market == "moneyline":
        return None
    rows = rows_of(quotes, clock)
    line = market_line(rows, market)
    for row in usable(rows):
        if row.first_line != line:
            continue
        for key, outcome_line, _ in row.outcomes:
            if key == outcome_key:
                return outcome_line
    return None


# ------------------------------------------------------------------- methods
def event_score(event: dict[str, Any]) -> dict[str, Any]:
    """``event.score``: the provider's score, or null for both sides."""
    score = event["score"]
    return {"home": score[0] if score else None, "away": score[1] if score else None}


def best_moneyline(event: dict[str, Any], quotes: Sequence[Quote], clock: Clock) -> dict[str, Any]:
    """``odds.best_moneyline``: best usable moneyline price per side and its book; all null
    for a final event."""
    best = {} if event["status"] == "final" else best_of(usable(rows_of(quotes, clock)))
    out: dict[str, Any] = {}
    for side in ("home", "away", "draw"):
        out[side] = price_formats(best[side][0]) if side in best else None
    for side in ("home", "away", "draw"):
        out[f"{side}_book"] = best[side][1] if side in best else None
    return out


def stale_after(clock: Clock) -> dict[str, Any]:
    """``odds.stale_after``: the stale threshold that applies (a setting, shown)."""
    return {"stale_after_seconds": clock["stale_after_seconds"]}


def book_rows(quotes: Sequence[Quote], clock: Clock, market: str) -> dict[str, Any]:
    """``odds.book_rows``: every book's quote as shown, one inner list per book."""
    rows = rows_of(quotes, clock)
    compared = {r.index for r in comparable(rows, market)}
    best = best_of([r for r in rows if r.index in compared])
    shown = [list(zip(r.outcomes, r.prices, strict=False)) for r in rows]
    return {
        "book_keys": [r.book for r in rows],
        "stale": [r.stale for r in rows],
        "outcome_keys": [[o[0] for o, _ in pairs] for pairs in shown],
        "is_best": [
            [r.index in compared and price == best[o[0]][0] for o, price in pairs]
            for r, pairs in zip(rows, shown, strict=True)
        ],
        "lines": [[o[1] for o, _ in pairs] for pairs in shown],
        "prices": [[price_formats(price) for _, price in pairs] for pairs in shown],
    }


def market_consensus_line(quotes: Sequence[Quote], clock: Clock, market: str) -> dict[str, Any]:
    """``odds.consensus_line``: most common usable line (null for moneyline)."""
    return {"line": market_line(rows_of(quotes, clock), market)}


def consensus_probability(quotes: Sequence[Quote], clock: Clock, market: str) -> dict[str, Any]:
    """``odds.consensus_probability``: mean multiplicative no-vig probability per outcome
    over the compared books (6 places), and how many books."""
    compared = comparable(rows_of(quotes, clock), market)
    sums: dict[str, float] = {}
    for row in compared:
        fair = no_vig(row.prices).fair_probabilities
        for (key, _, _), probability in zip(row.outcomes, fair, strict=True):
            sums[key] = sums.get(key, 0.0) + probability
    count = len(compared)
    return {
        "books_used": count,
        "outcome_keys": list(sums),
        "probabilities": [round(total / count, 6) for total in sums.values()],
    }


def hold(quotes: Sequence[Quote]) -> dict[str, Any]:
    """``odds.hold``: each priced book's hold, 1 - 1/sum(implied probabilities), 6 places.
    Every book with two or more prices counts, stale or suspended (not a closed one)."""
    priced = [
        (book, [american_to_decimal(a) for _, _, a in outcomes])
        for book, status, _, outcomes in quotes
        if api_status(status) != "unavailable"
    ]
    priced = [(book, prices) for book, prices in priced if len(prices) >= 2]
    return {
        "book_keys": [book for book, _ in priced],
        "holds": [round(no_vig(prices).hold, 6) for _, prices in priced],
    }


def best_prices(quotes: Sequence[Quote], clock: Clock, market: str) -> dict[str, Any]:
    """``odds.best_prices``: best price per outcome among the compared books."""
    best = best_of(comparable(rows_of(quotes, clock), market))
    return {
        "outcome_keys": list(best),
        "book_keys": [book for _, book, _ in best.values()],
        "prices": [price_formats(price) for price, _, _ in best.values()],
        "lines": [line for _, _, line in best.values()],
    }


def history_points(series: Sequence[Sequence[Any]]) -> dict[str, Any]:
    """``history.points``: each recorded price and line, one inner list per series."""
    return {
        "book_keys": [s[0] for s in series],
        "outcome_keys": [s[1] for s in series],
        "timestamps": [[p[0] for p in s[2]] for s in series],
        "lines": [[p[1] for p in s[2]] for s in series],
        "prices": [[price_formats(american_to_decimal(p[2])) for p in s[2]] for s in series],
    }


# ---------------------------------------------------------------- value screen
def _value_groups(
    quotes: Sequence[Quote], clock: Clock, market: str
) -> dict[tuple[float | None, tuple[str, ...]], list[Row]]:
    """Usable quotes grouped by line and outcome keys: books are only comparable on the
    same line with the same outcomes."""
    groups: dict[tuple[float | None, tuple[str, ...]], list[Row]] = {}
    for row in usable(rows_of(quotes, clock)):
        line = row.first_line if market != "moneyline" else None
        groups.setdefault((line, tuple(o[0] for o in row.outcomes)), []).append(row)
    return groups


def value_candidates(
    quotes: Sequence[Quote], clock: Clock, market: str
) -> list[tuple[float | None, str, str]]:
    """``(line, outcome keys joined by "|", outcome key)`` of every outcome whose best price
    beats the consensus of the other books (positive EV, :func:`value.is_listed`): the
    rows of the value screen."""
    found = []
    for (line, keys), group in _value_groups(quotes, clock, market).items():
        quotes_in = [BookQuote(book=r.book, prices=list(r.prices)) for r in group]
        for index, key in enumerate(keys):
            result = best_price_vs_consensus(quotes_in, index)
            if is_listed(result):
                found.append((line, "|".join(keys), key))
    return found


def value_best_vs_consensus(
    quotes: Sequence[Quote],
    clock: Clock,
    market: str,
    line: float | None,
    keys: str,
    outcome: str,
) -> dict[str, Any]:
    """``value.best_vs_consensus``: the best usable price of one outcome against the mean
    no-vig probability of the other books on the same line (the best book left out, at
    least two others), and its EV per unit at that price."""
    group = _value_groups(quotes, clock, market).get((line, tuple(keys.split("|"))), [])
    index = keys.split("|").index(outcome)
    result = best_price_vs_consensus(
        [BookQuote(book=r.book, prices=list(r.prices)) for r in group], index
    )
    if result is None:
        raise ValueError("no comparison for this outcome")
    row = next(r for r in group if r.book == result.best_book)
    return {
        "book_key": result.best_book,
        "outcome_key": outcome,
        "line": row.outcomes[index][1],
        "best_price": price_formats(result.best_price),
        "consensus_probability": round(result.consensus_probability, 6),
        "books_in_consensus": result.books_in_consensus,
        "edge": round(result.ev.ev_per_unit, 6),
        "breakeven_probability": round(result.ev.breakeven_probability, 6),
        "stale_after_seconds": clock["stale_after_seconds"],
    }


def value_consensus_stress(
    quotes: Sequence[Quote],
    clock: Clock,
    market: str,
    line: float | None,
    keys: str,
    outcome: str,
) -> dict[str, Any]:
    """``value.consensus_stress`` (F09): every book of one value row's comparison, the best
    book included, with its quote's age and its own no-vig probability, and the
    comparison recomputed without it (:func:`value.consensus_stress`). Ages are whole
    seconds at ``clock["now"]``; a quote up to the clock-skew allowance ahead counts as 0."""
    group = _value_groups(quotes, clock, market).get((line, tuple(keys.split("|"))), [])
    index = keys.split("|").index(outcome)
    result = consensus_stress([BookQuote(book=r.book, prices=list(r.prices)) for r in group], index)
    if result is None:
        raise ValueError("no comparison for this outcome")
    now = parse_time(clock["now"])
    assert now is not None
    stamps = [quotes[r.index][2] for r in group]
    ages = []
    for stamp in stamps:
        updated = parse_time(stamp)
        assert updated is not None  # a usable quote has a timestamp
        ages.append(max(0, math.floor((now - updated).total_seconds())))
    removals = result.removals
    return {
        "best_book_key": result.value.best_book,
        "as_of": clock["now"],
        "book_keys": [r.book for r in removals],
        "roles": [r.role for r in removals],
        "last_updated": stamps,
        "age_seconds": ages,
        "no_vig_probabilities": [round(r.no_vig_probability, 6) for r in removals],
        "best_without_keys": [r.best_book_without for r in removals],
        "consensus_without": [
            None if r.consensus_without is None else round(r.consensus_without, 6) for r in removals
        ],
        "edge_without": [
            None if r.edge_without is None else round(r.edge_without, 6) for r in removals
        ],
        "erases": [r.erases for r in removals],
        "coverage_min_books": result.coverage_min_books,
        "thin_coverage": result.thin_coverage,
        "one_book_erases": result.one_book_erases,
        "fragile": result.fragile,
    }


# ------------------------------------------------------- open scorecards (F12)
def value_group(
    quotes: Sequence[Quote],
    clock: Clock,
    market: str,
    group_line: float | None,
    keys: str,
) -> list[Row] | None:
    """The usable rows of one comparison group of the value screen (``_value_groups``:
    one line, one set of outcome keys), or ``None`` when no usable book quotes it."""
    group = _value_groups(quotes, clock, market).get((group_line, tuple(keys.split("|"))))
    return group or None


def value_check_counts(quotes: Sequence[Quote], clock: Clock, market: str) -> tuple[int, int]:
    """``(checks, abstentions)`` of one market read by the value screen: every outcome of
    every comparison group is one check, and an abstention when fewer than
    ``MIN_CONSENSUS_BOOKS`` other books quote that line (no comparison is made)."""
    checks = abstentions = 0
    for (_line, keys), group in _value_groups(quotes, clock, market).items():
        quotes_in = [BookQuote(book=r.book, prices=list(r.prices)) for r in group]
        for index in range(len(keys)):
            checks += 1
            if best_price_vs_consensus(quotes_in, index) is None:
                abstentions += 1
    return checks, abstentions
