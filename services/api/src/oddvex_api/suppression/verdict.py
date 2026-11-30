"""The answer of the suppression hook, and the response header that reports it.

A leaf module: it imports nothing from the application, so ``board.py``, ``deps.py`` and
the tests can import it without an import cycle (``hook.py`` reads the profile, which
reads the flags, which import ``deps``, which imports ``board``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

#: Set on every answer of an opportunity surface given to a suppressed viewer. Its value
#: is who started the quiet: ``user`` (the user's own Quiet Mode) or ``plan`` (a quiet
#: that Plan Mode started). Absent otherwise. F11 shows its "paused" notice from it.
HEADER = "X-OddVex-Suppressed"

#: The ``error.code`` of a refused action (409): posting a pick or arming a line-move
#: alert while suppressed, both of which would read a current price or line.
SUPPRESSED_CODE = "suppressed"
SUPPRESSED_MESSAGE = (
    "Current prices and lines are paused while Quiet Mode is on. Your bets, records and "
    "settings are still here."
)

Source = Literal["user", "plan"]


@dataclass(frozen=True, slots=True)
class Verdict:
    #: Market content and notifications are withheld from this user right now.
    suppressed: bool
    #: Who started the quiet; None when not suppressed.
    source: Source | None


NOT_SUPPRESSED = Verdict(False, None)
