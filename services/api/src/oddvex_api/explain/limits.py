"""The request-body limits of the explain routes (F07), in one place.

Every other route keeps ``max_body_bytes`` (64 KiB). Each explain route that takes a body
gets a limit sized from the largest body a client can legitimately send it, so no figure a
screen shows is refused for its size:

- ``POST /v1/explain`` carries a tagged provenance. ``max_explain_body_bytes`` (128 KiB),
  and the tagger leaves room for the path and ``shown`` (``provenance.tag.BODY_MARGIN``).
- ``POST /v1/bets/explain`` carries no provenance, but ``shown`` can be one plotted series
  of the bet summary or the analytics (the profit chart: one point per settlement day).
  Every list in a bet, the summary and the analytics has at most one item per bet of the
  account (the timeline, ``by_month`` and the other breakdowns group bets), or a fixed
  small number (a bet's legs, at most 20; the weekdays, the odds bands, the stake and CLV
  buckets). So its largest body is ``max_bets_per_user`` numbers of the longest JSON text
  plus the rest of the request, and the limit follows ``max_bets_per_user``.

Standard library only; ``main.py`` passes :func:`body_limits` to the body-size middleware.
"""

from __future__ import annotations

from typing import Any

EXPLAIN_PATH = "/v1/explain"
BET_EXPLAIN_PATH = "/v1/bets/explain"

#: The longest JSON text of one number with its separator: a double written with 17
#: significant digits, sign and exponent (``-1.2345678901234567e-308``, 24 characters,
#: by Python and by JavaScript), plus ``", "``.
MAX_NUMBER_TEXT = 26
#: Everything in a ``POST /v1/bets/explain`` body but ``shown``'s numbers: the path (at most
#: 300 characters), ``source``, ``bet_id`` (at most 64), ``include_record`` and the JSON
#: around them (about 450 B), with room to spare.
BET_BODY_MARGIN = 2 * 1024


def bet_explain_body_bytes(settings: Any) -> int:
    """The body limit of ``POST /v1/bets/explain``: a series of ``max_bets_per_user``
    numbers of the longest text, plus the rest of the request; never below the global
    limit. 132,048 B (about 129 KiB) at the default 5,000 bets."""
    series = settings.max_bets_per_user * MAX_NUMBER_TEXT + BET_BODY_MARGIN
    return max(int(settings.max_body_bytes), series)


def body_limits(settings: Any) -> dict[str, int]:
    """The per-path overrides of the body-size middleware: every explain route that takes
    a body, and its limit."""
    return {
        EXPLAIN_PATH: int(settings.max_explain_body_bytes),
        BET_EXPLAIN_PATH: bet_explain_body_bytes(settings),
    }
