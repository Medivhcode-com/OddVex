"""Whether an answer restates its prices in dollars (F06). No imports, so the builders
(``board.py``, ``bets/service.py``, the calculators) can take it without a cycle."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DollarView:
    """Whether this answer restates its prices in dollars. Only
    ``dollar_view.deps.get_dollar_view`` makes an "on" value."""

    on: bool


#: No dollars: the default of every builder (the worker, seeds, archive and export).
DOLLARS_OFF = DollarView(on=False)
