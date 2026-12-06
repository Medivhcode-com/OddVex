"""The Leak Report's bounds (F03). Placeholders the Founder may change (OQ-60)."""

from __future__ import annotations

#: Most bets in one week that get cost and CLV figures (and archive reads). Above it
#: those two sections say ``too_many_bets``; the results are still given.
MAX_BETS_PER_WEEK = 200
#: Most weeks back any plan may ask for: the archive keeps a game's closing capture 400
#: days, so 52 weeks of CLV reproduce. Every catalog allowance is at most this.
HISTORY_MAX_WEEKS = 52
#: Report builds at once in one API process (``leak_build_slot``).
LEAK_BUILDS_AT_ONCE = 2
#: Seconds a build waits for a slot before ``429 leak_report_busy``.
LEAK_BUILD_WAIT_SECONDS: float = 10
