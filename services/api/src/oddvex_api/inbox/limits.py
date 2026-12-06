"""The sync inbox's fixed rules and caps (F02). Constants, not settings: none of them
needs to differ between deployments, so nothing has to reach a container.

They are read through this module at call time (``limits.MAX_INBOX_RESOLUTIONS``), so a
test can lower one.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

#: A synced bet and a hand-entered bet placed at most this far apart (inclusive) can be
#: the same bet (with the same book, stake, price, leg count and leg markets, and legs that
#: agree: ``detect.legs_agree``).
DUPLICATE_WINDOW = timedelta(hours=48)
#: How many hand-entered bets (the nearest in time, with the synced bet's book, stake,
#: price and markets) a synced bet's legs are compared with. Bounds the work of one read
#: whatever the ledger holds; a pair beyond it is not reported (never a wrong report).
MAX_DUPLICATE_PROBES = 8
#: A settled payout that differs from the source's by more than this is a disagreement.
PAYOUT_TOLERANCE = Decimal("0.01")
#: Corrections and dismissals stored per account, undone ones included. When it is
#: reached, the oldest undone entry is deleted to make room (its audit entries stay); only
#: an account whose every entry is still in force is refused.
MAX_INBOX_RESOLUTIONS = 10_000
#: Merged date ranges kept per account when the inbox is read (the latest ones).
MAX_COVERAGE_INTERVALS = 1_000
#: Date ranges listed per account in the inbox answer (newest first).
SHOWN_COVERAGE_INTERVALS = 50
#: Ids per ``IN (...)`` lookup.
LOOKUP_CHUNK = 500
#: Paging bounds of the two list routes.
INBOX_PAGE_MAX = 200
RESOLUTION_PAGE_MAX = 100
MAX_OFFSET = 10_000
#: The inbox list's own offset bound, above the most exceptions an account can have: at
#: most 999 gaps per connection, one connection per provider (production registers one),
#: and at most one duplicate or grading exception per bet at the 5,000-bet cap. So every
#: exception can be paged to while fewer than about 90 providers are registered.
INBOX_MAX_OFFSET = 100_000
