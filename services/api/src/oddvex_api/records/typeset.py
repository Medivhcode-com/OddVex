"""Text measurement and line wrapping for the preparer packet's PDF (F05).

Strings in, strings out: this module measures text in points and splits it into lines that
fit a column. It never sees an amount as a number (amounts reach it as the report's text),
so it is not one of P0.2's figure builders; ``tests/test_records_report.py`` checks that it
imports nothing from ``quant`` or the schemas.

Widths are the advance widths of Adobe's Core 14 AFM files (``Helvetica.afm`` and
``Helvetica-Bold.afm``, Copyright (c) 1985, 1987, 1989, 1990, 1997 Adobe Systems
Incorporated. All Rights Reserved. Helvetica is a trademark of Linotype-Hell AG and/or its
subsidiaries). Modified: only the printable ASCII characters are kept, each as the larger of
the two fonts' widths, and every other character is given the widest glyph of either font,
so a measured line is never narrower than the line drawn in either weight. The test checks
the table against the AFM metrics that ``pypdf`` ships.
"""

from __future__ import annotations

#: Advance widths in 1/1000 em of the characters 32 (space) to 126 (``~``), each the larger
#: of Helvetica and Helvetica-Bold.
ASCII_WIDTHS: tuple[int, ...] = (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    1015, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
)  # fmt: skip
#: Any other character: the widest glyph of either font (``@`` in Helvetica, 1015).
WIDEST = 1015


def clean(text: str) -> str:
    """``text`` without control characters (the PDF draws none of them)."""
    return "".join(ch for ch in text if ch >= " " and ch != "\x7f")


def _units(ch: str) -> int:
    code = ch.encode("cp1252", errors="replace")[0]
    return ASCII_WIDTHS[code - 32] if 32 <= code < 127 else WIDEST


def text_units(text: str) -> int:
    """The width of ``text`` in 1/1000 em (at most the drawn width in either weight)."""
    return sum(_units(ch) for ch in text)


def wrap(text: str, width: float, size: float) -> list[str]:
    """``text`` (control characters removed) as lines no wider than ``width`` points at
    ``size`` points. Words break at spaces (the space at a break is dropped); a word wider
    than the column breaks between characters. Every other character is kept, in order.
    Always at least one line (``[""]`` for empty text)."""
    limit = width * 1000 / size
    space = _units(" ")
    lines: list[str] = []
    current: str | None = None
    current_units = 0
    for word in clean(text).split(" "):
        word_units = text_units(word)
        if current is not None and current_units + space + word_units <= limit:
            current, current_units = f"{current} {word}", current_units + space + word_units
            continue
        if current is not None:
            lines.append(current)
        while word_units > limit and len(word) > 1:
            cut, used = 0, 0
            while cut < len(word) and used + _units(word[cut]) <= limit:
                used += _units(word[cut])
                cut += 1
            cut = max(cut, 1)
            lines.append(word[:cut])
            word = word[cut:]
            word_units = text_units(word)
        current, current_units = word, word_units
    lines.append(current or "")
    return lines
