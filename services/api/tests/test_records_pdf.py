"""F05: the packet's PDF writer never cuts text. Every cell wraps within its column,
measured with the fonts' own widths, and the wrapped rows count toward the page bound."""

from __future__ import annotations

import ast
import io
from pathlib import Path

import pypdf
from hypothesis import given, settings
from hypothesis import strategies as st
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS

from oddvex_api.records import pdf, typeset

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"


def test_widths_are_the_afm_widths_and_never_narrower_than_either_font() -> None:
    regular = CORE_FONT_METRICS["Helvetica"].character_widths
    bold = CORE_FONT_METRICS["Helvetica-Bold"].character_widths
    for code in range(32, 127):
        ch = chr(code)
        assert typeset.ASCII_WIDTHS[code - 32] == max(regular[ch], bold[ch]), ch
    assert max(*regular.values(), *bold.values()) == typeset.WIDEST
    for code in range(128, 256):
        try:
            ch = bytes([code]).decode("cp1252")
        except UnicodeDecodeError:
            continue
        assert typeset.text_units(ch) >= max(regular.get(ch, 0), bold.get(ch, 0)), hex(code)


_TEXT = st.lists(
    st.sampled_from([*"aW iI.-0é@\u0001€\u4e2d", "  ", "Sportsbook", "W" * 70]), max_size=60
).map("".join)


@settings(max_examples=300, deadline=None, derandomize=True)
@given(text=_TEXT, width=st.integers(min_value=1, max_value=516))
def test_wrap_keeps_every_character_and_fits_its_column(text: str, width: int) -> None:
    pieces = typeset.wrap(text, width, pdf.FONT_SIZE)
    assert pieces
    limit = width * 1000 / pdf.FONT_SIZE
    for piece in pieces:
        assert typeset.text_units(piece) <= limit or len(piece) == 1
    # The pieces are the text in order: every character but a space is kept, and at most
    # the one space at each break is dropped (a break inside a word drops nothing).
    cleaned, joined = typeset.clean(text), "".join(pieces)
    assert joined.replace(" ", "") == cleaned.replace(" ", "")
    assert 0 <= cleaned.count(" ") - joined.count(" ") <= len(pieces) - 1


def test_a_line_wraps_into_rows_and_the_rows_count_toward_pages() -> None:
    name = "Borgata Online Sportsbook " + "W" * 54
    line = pdf.Line(((0, name), (300, "12.00")))
    rows = pdf.rows_of(line)
    assert pdf.column_widths(line) == [300 - pdf.GAP, pdf.USABLE_WIDTH - 300]
    # 34 W (944/1000 em each, 9 pt) fill 289 of the 294 points; the name is never cut.
    assert rows == [
        (False, ((0, "Borgata Online Sportsbook"), (300, "12.00"))),
        (False, ((0, "W" * 34),)),
        (False, ((0, "W" * 20),)),
    ]
    # 55 one-row lines, then a three-row line: it does not fit on page 1, so it starts
    # page 2.
    lines = [pdf.text_line("x")] * (pdf.LINES_PER_PAGE - 2) + [line]
    assert [len(page) for page in pdf.layout(lines)] == [pdf.LINES_PER_PAGE - 2, 3]
    assert pdf.page_count(lines) == 2


def test_the_drawn_text_is_the_whole_text() -> None:
    long = "Fixture Book " + "Q" * 70 + " ends here"
    explanation = " ".join(f"word{n}" for n in range(200))
    # Text of any length gets a line of its own (as the packet does), so its rows are
    # read in order; a row of short cells sits beside nothing that wraps.
    lines = [
        pdf.text_line(long),
        pdf.Line(((0, "Net"), (200, "-999999999999.99"))),
        pdf.text_line(explanation),
    ]
    data = pdf.render(lines, title="t", max_pages=5)
    reader = pypdf.PdfReader(io.BytesIO(data), strict=True)
    text = "".join("\n".join(page.extract_text() for page in reader.pages).split())
    assert "".join(long.split()) in text
    assert "".join(explanation.split()) in text
    assert "-999999999999.99" in text and "..." not in text


def test_cell_offsets_must_rise_within_the_page() -> None:
    for cells in (((10, "a"), (10, "b")), ((20, "a"), (10, "b")), ((pdf.USABLE_WIDTH, "a"),)):
        try:
            pdf.rows_of(pdf.Line(cells))
        except ValueError:
            continue
        raise AssertionError(cells)


def test_typeset_measures_text_only() -> None:
    """``typeset`` is not one of P0.2's figure builders (it uses ``sum(`` on glyph widths):
    it imports nothing but the standard library and takes and returns only text and
    points, never the report's models or a quant function."""
    tree = ast.parse((SRC / "records" / "typeset.py").read_text())
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)]
    assert [getattr(node, "module", None) for node in imports] == ["__future__"]


def test_packet_columns_fit_their_widest_values() -> None:
    """Every table column of the packet holds its widest value on one row: the largest
    stored amount, four-digit counts, the longest status word and kind, and the headers.
    Text of any length (names, labels) is never put in a column."""
    from oddvex_api.records import export

    widest = "-999999999999.99"
    day_status = max(export.DAY_STATUS_WORDS.values(), key=typeset.text_units)
    kind = max(export.KIND_WORDS.values(), key=typeset.text_units)
    rows = [
        export._row(
            export._DAYS,
            ("Date", "Bets", "Winnings", "Losses", "Net", "Lines", "Stmt net", "Status"),
            True,
        ),
        export._row(
            export._DAYS, ("2026-12-31", 9999, widest, widest, widest, 9999, widest, day_status)
        ),
        export._row(export._BOOK, ("", "Bets", "Winnings", "Losses", "Net"), True),
        export._row(export._BOOK, ("Tracker, covered days", 9999, widest, widest, widest)),
        export._row(export._MISSING, ("From", "To", "Days", "Bets"), True),
        export._row(export._MISSING, ("2026-12-31", "2026-12-31", 366, 9999)),
        export._row(export._STATEMENTS, ("Kind", "From", "To"), True),
        export._row(export._STATEMENTS, (kind, "2026-12-31", "2026-12-31")),
        export._row(export._TOTALS, ("Settled bets without an amount (left out)", widest)),
        export._row(export._TOTALS, ("Deductible losses (estimate)", widest)),
    ]
    assert [len(pdf.rows_of(line)) for line in rows] == [1] * len(rows)


def test_wrapped_rows_past_the_page_bound_are_refused_after_layout() -> None:
    """The line count passes the pre-check (30 lines fit in one page of 57 rows), but each
    line wraps onto two rows: 60 rows need two pages, so ``max_pages=1`` refuses it."""
    two_rows = pdf.text_line("W" * 70)
    assert len(pdf.rows_of(two_rows)) == 2
    lines = [two_rows] * 30
    assert len(lines) <= pdf.LINES_PER_PAGE and pdf.page_count(lines) == 2
    try:
        pdf.render(lines, title="t", max_pages=1)
    except pdf.PacketTooLarge as refused:
        assert refused.args == (2,)
    else:
        raise AssertionError("60 rows were drawn on one page")
    assert pdf.render(lines, title="t", max_pages=2).startswith(b"%PDF-1.4")
