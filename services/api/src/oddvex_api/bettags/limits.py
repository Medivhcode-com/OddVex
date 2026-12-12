"""Bet tags (F15): every cap, in one place. Independent of the plan: the plan's allowance
(``entitlements/catalog.py``, ``bet_tags``) is below :data:`MAX_TAGS` or unlimited."""

from __future__ import annotations

#: Tags one account can hold ("unlimited" on a paid plan means this).
MAX_TAGS = 100
#: Tags one bet can carry. Tags beyond it are not added (``skipped_full``).
MAX_TAGS_PER_BET = 5
#: Bulk rules one account can hold.
MAX_RULES = 20
#: Longest tag name, in characters, as typed (stripped).
NAME_LENGTH = 40
#: Longest folded name (``textnorm.fold``): NFKC can expand one character up to 18-fold.
FOLDED_LENGTH = 255
#: Longest text condition of a rule, per key (the column it is compared with).
CONDITION_LENGTH = {"sportsbook": 80, "sport": 32, "market": 40}
#: Data rows one CSV import request may carry. This is the bound that applies: the header
#: may stop after leg group 1 (24 columns), and 500 such rows fit in the 64 KiB body
#: (at the measured 110 B a row, about 580 would). Measured: 500 rows, 55,331 B, peak
#: 7.5 MB of Python allocation.
MAX_IMPORT_ROWS = 500
#: Bets one CSV export page carries.
EXPORT_PAGE = 100
#: Problems one refused CSV import lists (``details.problems``); ``details.more`` counts
#: the rest.
MAX_PROBLEMS = 50
#: Reserved under the request body limit for the JSON envelope of a CSV import part
#: (``{"csv": ..., "first_row": ...}``): the web client keeps each part's body under
#: ``max_body_bytes - IMPORT_BODY_MARGIN``.
IMPORT_BODY_MARGIN = 1024
