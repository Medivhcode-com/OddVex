"""Best price against the no-vig consensus of the other books (quant.value)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from oddvex_api.quant import QuantError, expected_value, no_vig
from oddvex_api.quant.value import (
    MIN_CONSENSUS_BOOKS,
    BookQuote,
    best_price_vs_consensus,
    consensus_probability,
)

A = BookQuote("a", [Decimal("2.10"), Decimal("1.80")])
B = BookQuote("b", [Decimal("2.00"), Decimal("1.90")])
C = BookQuote("c", [Decimal("1.95"), Decimal("1.95")])


def test_known_values_two_way() -> None:
    result = best_price_vs_consensus([A, B, C], 0)
    assert result is not None
    assert result.best_book == "a" and result.best_price == Decimal("2.10")
    assert result.books_in_consensus == 2
    # B: (1/2.00) / (1/2.00 + 1/1.90) = 19/39. C: 1/2. Mean = 77/156.
    assert result.consensus_probability == pytest.approx(77 / 156, abs=1e-12)
    # EV per unit = p * decimal - 1 = 77/156 * 2.10 - 1 = 5.7/156.
    assert result.ev.ev_per_unit == pytest.approx(5.7 / 156, abs=1e-12)
    assert result.ev.breakeven_probability == pytest.approx(1 / 2.10, abs=1e-12)


def test_the_best_book_is_excluded_from_its_own_consensus() -> None:
    result = best_price_vs_consensus([A, B, C], 0)
    assert result is not None
    with_itself = consensus_probability([A, B, C], 0)
    assert with_itself == pytest.approx(113 / 234, abs=1e-12)
    without = consensus_probability([B, C], 0)
    assert result.consensus_probability == without != with_itself
    # A's long price on outcome 0 pulls its own fair probability down, so leaving it in
    # would understate the consensus it is compared with.
    assert no_vig(A.prices).fair_probabilities[0] == pytest.approx(6 / 13)
    assert with_itself < without


def test_the_other_side_has_its_own_best_book_and_consensus() -> None:
    result = best_price_vs_consensus([A, B, C], 1)
    assert result is not None
    assert result.best_book == "c" and result.best_price == Decimal("1.95")
    # Others are A (7/13 for outcome 1) and B (20/39).
    assert result.consensus_probability == pytest.approx((7 / 13 + 20 / 39) / 2, abs=1e-12)
    assert result.ev.ev_per_unit == pytest.approx((7 / 13 + 20 / 39) / 2 * 1.95 - 1, abs=1e-12)


def test_edge_is_quant_ev_at_the_consensus_probability() -> None:
    result = best_price_vs_consensus([A, B, C], 0)
    assert result is not None
    assert result.ev == expected_value(result.consensus_probability, result.best_price)


def test_identical_books_have_a_negative_edge_equal_to_the_margin() -> None:
    books = [BookQuote(name, [Decimal("1.909091"), Decimal("1.909091")]) for name in "abc"]
    result = best_price_vs_consensus(books, 0)
    assert result is not None
    assert result.best_book == "a"  # the first book wins a tie
    assert result.consensus_probability == pytest.approx(0.5)
    assert result.ev.ev_per_unit == pytest.approx(0.5 * 1.909091 - 1, abs=1e-9)
    assert result.ev.ev_per_unit < 0


def test_three_way_market() -> None:
    books = [
        BookQuote("a", [Decimal("2.60"), Decimal("3.40"), Decimal("2.90")]),
        BookQuote("b", [Decimal("2.40"), Decimal("3.30"), Decimal("3.00")]),
        BookQuote("c", [Decimal("2.45"), Decimal("3.20"), Decimal("3.10")]),
    ]
    result = best_price_vs_consensus(books, 0)
    assert result is not None and result.best_book == "a"

    def fair(prices: list[float]) -> float:
        implied = [1 / p for p in prices]
        return implied[0] / sum(implied)

    expected = (fair([2.40, 3.30, 3.00]) + fair([2.45, 3.20, 3.10])) / 2
    assert result.consensus_probability == pytest.approx(expected, abs=1e-12)
    assert result.ev.ev_per_unit == pytest.approx(expected * 2.60 - 1, abs=1e-12)


@pytest.mark.parametrize("books", [[], [A], [A, B]])
def test_fewer_than_two_other_books_is_skipped(books: list[BookQuote]) -> None:
    assert MIN_CONSENSUS_BOOKS == 2
    assert best_price_vs_consensus(books, 0) is None


def test_min_other_books_can_be_raised_or_lowered() -> None:
    assert best_price_vs_consensus([A, B, C], 0, min_other_books=3) is None
    one = best_price_vs_consensus([A, B], 0, min_other_books=1)
    assert one is not None and one.books_in_consensus == 1
    assert one.consensus_probability == pytest.approx(19 / 39)
    with pytest.raises(QuantError):
        best_price_vs_consensus([A, B, C], 0, min_other_books=0)


def test_invalid_input_is_rejected() -> None:
    with pytest.raises(QuantError):
        best_price_vs_consensus([A, B, C], 2)  # no such outcome
    with pytest.raises(QuantError):
        best_price_vs_consensus([A, B, C], -1)
    with pytest.raises(QuantError):
        best_price_vs_consensus([A, B, BookQuote("a", C.prices)], 0)  # a book twice
    with pytest.raises(QuantError):
        best_price_vs_consensus([A, B, BookQuote("d", [Decimal("1.0"), Decimal("2.0")])], 0)
    with pytest.raises(QuantError):
        best_price_vs_consensus([A, B, BookQuote("d", [Decimal("2.0")])], 0)  # one-sided book
    with pytest.raises(QuantError):
        consensus_probability([], 0)


_price = st.decimals(min_value=Decimal("1.05"), max_value=Decimal("15"), places=3)


@given(st.lists(st.tuples(_price, _price), min_size=3, max_size=8), st.integers(0, 1))
def test_properties(prices: list[tuple[Decimal, Decimal]], index: int) -> None:
    books = [BookQuote(f"book{i}", list(pair)) for i, pair in enumerate(prices)]
    result = best_price_vs_consensus(books, index)
    assert result is not None
    assert result.best_price == max(pair[index] for pair in prices)
    assert result.books_in_consensus == len(books) - 1
    assert 0 < result.consensus_probability < 1
    others = [b for b in books if b.book != result.best_book]
    assert result.consensus_probability == pytest.approx(consensus_probability(others, index))
    assert result.ev.ev_per_unit == pytest.approx(
        result.consensus_probability * float(result.best_price) - 1, abs=1e-9
    )
    # The two sides' consensus over the same books sums to 1.
    assert consensus_probability(others, 0) + consensus_probability(others, 1) == pytest.approx(1)


# ------------------------------------------------- F09: consensus stress test
def _ml(book: str, home: int, away: int) -> BookQuote:
    from oddvex_api.quant.odds import american_to_decimal

    return BookQuote(book, [american_to_decimal(home), american_to_decimal(away)])


_NORTHLINE = ("northline", 150, -190)
#: The F09 fixtures (docs/features/f09.md): northline +150 is the best home price in each.
STRESS_FIXTURES: dict[str, list[tuple[str, int, int]]] = {
    "DRIVER": [
        _NORTHLINE,
        ("cardinal", 145, -185),
        ("summit", 140, -180),
        ("kestrel", 142, -182),
        ("blueharbor", 100, -120),
    ],
    "OUTLIER": [
        _NORTHLINE,
        ("cardinal", 115, -135),
        ("summit", 118, -140),
        ("kestrel", 112, -132),
        ("blueharbor", 120, -142),
    ],
    "ROBUST": [
        _NORTHLINE,
        ("cardinal", 146, -182),
        ("summit", 118, -140),
        ("kestrel", 112, -132),
        ("blueharbor", 120, -142),
    ],
    "THIN": [_NORTHLINE, ("cardinal", 146, -182), ("summit", 118, -140), ("kestrel", 112, -132)],
    "TWO": [_NORTHLINE, ("cardinal", 115, -135), ("summit", 118, -140)],
}


def _stress(name: str):  # type: ignore[no-untyped-def]
    from oddvex_api.quant.value import consensus_stress

    result = consensus_stress([_ml(*q) for q in STRESS_FIXTURES[name]], 0)
    assert result is not None
    return result


def test_quant_fragile_fires_when_one_book_drives_the_value() -> None:
    """The quant half of F09's first "Done when" line."""
    driver = _stress("DRIVER")
    assert driver.fragile and driver.one_book_erases and not driver.thin_coverage
    erasing = [r for r in driver.removals if r.erases]
    assert [(r.book, r.role) for r in erasing] == [("blueharbor", "consensus")]
    assert round(erasing[0].consensus_without or 0, 6) == 0.389883
    assert round(erasing[0].edge_without or 0, 6) == -0.025291
    assert round(erasing[0].no_vig_probability, 6) == 0.478261

    outlier = _stress("OUTLIER")
    assert outlier.fragile and outlier.one_book_erases and not outlier.thin_coverage
    erasing = [r for r in outlier.removals if r.erases]
    assert [(r.book, r.role, r.best_book_without) for r in erasing] == [
        ("northline", "best", "blueharbor")
    ]
    assert round(erasing[0].consensus_without or 0, 6) == 0.446959
    assert round(erasing[0].edge_without or 0, 6) == -0.016689

    robust = _stress("ROBUST")
    assert not robust.fragile and not robust.one_book_erases and not robust.thin_coverage
    assert not any(r.erases for r in robust.removals)
    for result in (driver, outlier, robust):
        assert [r.book for r in result.removals] == [
            "northline",
            "cardinal",
            "summit",
            "kestrel",
            "blueharbor",
        ]


def test_quant_thresholds_are_documented_constants(monkeypatch: pytest.MonkeyPatch) -> None:
    """The quant half of the second "Done when" line: both thresholds are module constants
    that every decision reads at call time."""
    from oddvex_api.quant import value

    assert value.STRESS_THIN_BELOW_BOOKS == 4
    assert value.LISTED_EDGE_ABOVE == 0.0
    assert _stress("ROBUST").coverage_min_books == 4
    monkeypatch.setattr(value, "STRESS_THIN_BELOW_BOOKS", 5)
    robust = _stress("ROBUST")
    assert robust.thin_coverage and robust.fragile and robust.coverage_min_books == 5
    monkeypatch.setattr(value, "STRESS_THIN_BELOW_BOOKS", 4)
    monkeypatch.setattr(value, "LISTED_EDGE_ABOVE", 0.07)
    robust = _stress("ROBUST")
    assert value.is_listed(robust.value)  # edge 0.072769
    assert [r.book for r in robust.removals if r.erases] == ["summit", "kestrel", "blueharbor"]


def test_quant_thin_coverage() -> None:
    thin = _stress("THIN")
    assert thin.thin_coverage and not thin.one_book_erases and thin.fragile
    assert thin.value.books_in_consensus == 3
    two = _stress("TWO")
    assert two.thin_coverage and two.one_book_erases and two.fragile
    assert all(
        r.erases
        and r.best_book_without is None
        and r.consensus_without is None
        and r.edge_without is None
        for r in two.removals
    )
    assert [r.role for r in two.removals] == ["best", "consensus", "consensus"]


def test_quant_stress_is_none_exactly_without_a_comparison() -> None:
    from oddvex_api.quant.value import consensus_stress

    for books in ([], [A], [A, B]):
        assert consensus_stress(books, 0) is None
        assert best_price_vs_consensus(books, 0) is None
    assert consensus_stress([A, B, C], 0) is not None
    assert consensus_stress([A, B, C], 0, min_other_books=3) is None
    with pytest.raises(QuantError):
        consensus_stress([A, B, C], 2)


def _direct(books: list[BookQuote], index: int, min_other_books: int = MIN_CONSENSUS_BOOKS):  # type: ignore[no-untyped-def]
    """The definition, one full comparison per removed book."""
    return {
        b.book: best_price_vs_consensus(
            [q for q in books if q.book != b.book], index, min_other_books
        )
        for b in books
    }


@settings(max_examples=150, deadline=None, derandomize=True)
@given(
    st.lists(st.tuples(_price, _price, _price), min_size=3, max_size=12),
    st.integers(0, 2),
    st.booleans(),
    st.integers(1, 3),
)
def test_quant_stress_equals_the_definition(
    prices: list[tuple[Decimal, Decimal, Decimal]], index: int, three_way: bool, min_other: int
) -> None:
    """The linear-time path is bit-identical to removing each book and comparing again."""
    from oddvex_api.quant import value

    width = 3 if three_way else 2
    index = index % width
    books = [BookQuote(f"book{i}", list(triple[:width])) for i, triple in enumerate(prices)]
    result = value.consensus_stress(books, index, min_other)
    whole = best_price_vs_consensus(books, index, min_other)
    assert (result is None) == (whole is None)
    if result is None:
        return
    assert result.value == whole
    assert len(result.removals) == result.value.books_in_consensus + 1 == len(books)
    assert [r.role for r in result.removals].count("best") == 1
    best = next(r for r in result.removals if r.role == "best")
    assert best.book == result.value.best_book
    direct = _direct(books, index, min_other)
    for removal, book in zip(result.removals, books, strict=True):
        assert removal.book == book.book
        assert removal.no_vig_probability == no_vig(book.prices).fair_probabilities[index]
        found = direct[book.book]
        if found is None:
            assert removal.best_book_without is None
            assert removal.consensus_without is None and removal.edge_without is None
        else:
            assert removal.best_book_without == found.best_book
            assert removal.consensus_without == found.consensus_probability
            assert removal.edge_without == found.ev.ev_per_unit
        assert removal.erases == (found is None or not found.ev.ev_per_unit > 0)
    assert result.thin_coverage == (result.value.books_in_consensus < 4)
    assert result.one_book_erases == any(r.erases for r in result.removals)
    assert result.fragile == (result.thin_coverage or result.one_book_erases)


@settings(max_examples=80, deadline=None, derandomize=True)
@given(st.lists(st.tuples(_price, _price), min_size=0, max_size=8), st.integers(0, 1))
def test_is_listed_is_the_old_listing_rule(prices: list[tuple[Decimal, Decimal]], i: int) -> None:
    from oddvex_api.quant.value import is_listed

    books = [BookQuote(f"book{n}", list(pair)) for n, pair in enumerate(prices)]
    result = best_price_vs_consensus(books, i)
    assert is_listed(result) == (result is not None and result.ev.ev_per_unit > 0)
