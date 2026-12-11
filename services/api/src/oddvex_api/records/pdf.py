"""A small, deterministic PDF writer for text tables (F05's preparer packet).

Written here with the standard library (``zlib``) because the packet is text only: one
font in two weights, fixed columns, no images. ``reportlab`` would add Pillow and several
megabytes to the API image; ``fpdf2`` is LGPL-3.0 and also pulls Pillow and fontTools.

PDF 1.4, US Letter, the standard Helvetica and Helvetica-Bold (not embedded),
``WinAnsiEncoding``, 9 pt text on 12 pt leading: :data:`LINES_PER_PAGE` rows a page.
Content streams are Flate-compressed. No creation date and no ``/ID``, so the same lines
always give the same bytes. A character outside Windows-1252 is written ``?`` (the CSV
files keep the exact text); control characters are dropped.

Nothing is ever cut. A :class:`Line` is a row of cells, each starting at an x offset and
ending :data:`GAP` points before the next cell (the last at the right margin). A cell wider
than its column wraps onto continuation rows under itself (:func:`.typeset.wrap`, measured
with the fonts' own widths), so one line can take several rows; the rows count toward the
page bound, and a line is kept on one page when it fits on one.
"""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from dataclasses import dataclass

from . import typeset

PAGE_WIDTH = 612
PAGE_HEIGHT = 792
MARGIN = 48
FONT_SIZE = 9
LEADING = 12
#: (792 - 2 x 48) / 12 = 58 rows fit between the margins; one is kept for the footer.
LINES_PER_PAGE = 57
#: Width available to the cells of a row: 612 - 2 x 48.
USABLE_WIDTH = PAGE_WIDTH - 2 * MARGIN
#: Points left empty between a cell and the next cell's column.
GAP = 6


class PacketTooLarge(ValueError):
    """More pages than the caller allows."""


@dataclass(frozen=True, slots=True)
class Line:
    #: ``(x offset in points from the left margin, text)`` per cell.
    cells: tuple[tuple[int, str], ...]
    bold: bool = False


def text_line(text: str, bold: bool = False) -> Line:
    return Line(((0, text),), bold)


#: One drawn row: bold or not, and ``(x offset, text)`` per cell that has text on it.
Row = tuple[bool, tuple[tuple[int, str], ...]]


def _encode(text: str) -> bytes:
    raw = typeset.clean(text).encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def column_widths(line: Line) -> list[float]:
    """The width in points each cell of ``line`` may fill."""
    starts = [x for x, _ in line.cells]
    if not starts or starts != sorted(set(starts)) or starts[0] < 0 or starts[-1] >= USABLE_WIDTH:
        raise ValueError(f"cell offsets must rise within the page: {starts}")
    ends = [nxt - GAP for nxt in starts[1:]] + [USABLE_WIDTH]
    return [end - start for start, end in zip(starts, ends, strict=True)]


def rows_of(line: Line) -> list[Row]:
    """The rows ``line`` takes: every cell wrapped to its column, nothing cut."""
    pieces = [
        typeset.wrap(text, width, FONT_SIZE)
        for (_, text), width in zip(line.cells, column_widths(line), strict=True)
    ]
    height = max(len(cell) for cell in pieces)
    return [
        (
            line.bold,
            tuple(
                (x, cell[row])
                for (x, _), cell in zip(line.cells, pieces, strict=True)
                if row < len(cell) and cell[row]
            ),
        )
        for row in range(height)
    ]


def layout(lines: Sequence[Line]) -> list[list[Row]]:
    """The rows of every page, :data:`LINES_PER_PAGE` at most a page. A line that does not
    fit in what is left of a page starts the next one, unless it is longer than a page."""
    pages: list[list[Row]] = [[]]
    for line in lines:
        rows = rows_of(line)
        if pages[-1] and len(pages[-1]) + len(rows) > LINES_PER_PAGE >= len(rows):
            pages.append([])
        for row in rows:
            if len(pages[-1]) == LINES_PER_PAGE:
                pages.append([])
            pages[-1].append(row)
    return pages


def page_count(lines: Sequence[Line]) -> int:
    return len(layout(lines))


def _content(rows: Sequence[Row], page: int, pages: int, footer: str) -> bytes:
    parts: list[bytes] = []
    for number, (bold, cells) in enumerate(rows):
        y = PAGE_HEIGHT - MARGIN - (number + 1) * LEADING
        font = b"/F2" if bold else b"/F1"
        for x, text in cells:
            parts.append(
                b"BT %s %d Tf %d %d Td (%s) Tj ET\n"
                % (font, FONT_SIZE, MARGIN + x, y, _encode(text))
            )
    parts.append(
        b"BT /F1 8 Tf %d %d Td (%s) Tj ET\n"
        % (MARGIN, MARGIN - LEADING, _encode(f"{footer} - page {page} of {pages}"))
    )
    return b"".join(parts)


def render(lines: Sequence[Line], *, title: str, max_pages: int) -> bytes:
    """The PDF of ``lines``, :data:`LINES_PER_PAGE` rows a page; :class:`PacketTooLarge`
    above ``max_pages`` (checked before anything is drawn; a line takes at least one row,
    so more lines than ``max_pages`` pages of rows are refused before they are laid out)."""
    if len(lines) > max_pages * LINES_PER_PAGE:
        raise PacketTooLarge(-(-len(lines) // LINES_PER_PAGE))
    laid_out = layout(lines)
    pages = len(laid_out)
    if pages > max_pages:
        raise PacketTooLarge(pages)
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # filled once the pages object exists
    pages_ref = add(b"")
    regular = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    bold = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    info = add(b"<< /Title (%s) /Producer (OddVex) >>" % _encode(title))
    kids: list[int] = []
    for page, rows in enumerate(laid_out):
        stream = zlib.compress(_content(rows, page + 1, pages, title), 6)
        content = add(
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(stream), stream)
        )
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] "
                b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>"
                % (pages_ref, PAGE_WIDTH, PAGE_HEIGHT, regular, bold, content)
            )
        )
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_ref
    objects[pages_ref - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % kid for kid in kids),
        len(kids),
    )
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        catalog,
        info,
        xref,
    )
    return bytes(out)
