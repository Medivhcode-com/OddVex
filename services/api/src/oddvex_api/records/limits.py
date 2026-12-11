"""Every bound of the records pack, in one place (F05). In-code constants: no setting,
so nothing needs to reach a container. ``docs/features/f05.md`` gives the arithmetic."""

from __future__ import annotations

#: Flags.
FLAG = "records_pack"
ESTIMATE_FLAG = "tax_estimate"
#: The entitlement feature, and the grant key that unlocks it once.
FEATURE = "records_pack"

# ------------------------------------------------------------------ storage
#: Imported statements one account can hold.
MAX_STATEMENTS = 60
#: Statement rows one account can hold, across its statements.
MAX_ROWS = 10_000
#: Data rows one file can hold.
MAX_ROWS_PER_STATEMENT = 2_000
#: Distinct sportsbooks (folded keys) one file can name.
MAX_BOOKS_PER_STATEMENT = 25
#: Distinct sportsbooks (folded keys) across one account's statements.
MAX_BOOKS_PER_ACCOUNT = 50

# ------------------------------------------------------------------- parsing
#: Characters of CSV text one import can send. The request body limit (64 KiB, the
#: ``max_body_bytes`` setting) applies on top: JSON escaping and non-ASCII text make the
#: body larger than the text, so the web client measures the encoded body instead.
MAX_CSV_CHARACTERS = 60_000
MAX_COLUMNS = 30
MAX_CELL_CHARACTERS = 200
LABEL_CHARACTERS = 80
SPORTSBOOK_CHARACTERS = 80
#: The longest folded sportsbook key (the ``sportsbook_key`` columns are String(255)).
MAX_KEY_CHARACTERS = 255
#: The longest a file's ``books`` (``[[name, key], ...]``) may be as stored: the JSON column
#: is written with ``json.dumps`` and its default ``ensure_ascii=True``, so a character
#: outside ASCII takes 6 characters (12 outside the Basic Multilingual Plane), a quote or
#: a backslash 2. Every file of printable ASCII names fits: at most 25 x (2 + 160 + 4 +
#: 160 + 2) + 2 x 24 + 2 = 8,250, names of 80 backslashes. The cap stops 25 long names in
#: other scripts from storing up to about 100 KB a statement (``docs/features/f05.md``).
MAX_BOOKS_JSON_CHARACTERS = 16_384
#: Problems listed in one ``statement_invalid`` answer.
MAX_LISTED_ERRORS = 20
#: The largest absolute amount accepted: Numeric(14, 2).
MAX_AMOUNT = "999999999999.99"
EARLIEST_DATE = "2000-01-01"
MAX_PERIOD_DAYS = 366

# -------------------------------------------------------------------- report
#: Sportsbooks one report can hold (the tracker's and the statements' together). Above
#: it the report is refused (422 ``too_many_sportsbooks``), never cut short.
MAX_REPORT_SPORTSBOOKS = 60
EARLIEST_TAX_YEAR = 2000
#: Report and export builds running at once in the process, and per user. Always on,
#: whatever ``rate_limit_enabled`` says: they bound memory.
BUILDS_AT_ONCE = 2
BUILDS_PER_USER = 1
#: Tax-year reports (``GET /v1/records/tax-years/{year}``) one user can ask for in a
#: minute; 429 ``rate_limited`` above it. Off with ``rate_limit_enabled``, like every
#: per-user ceiling. The export has the ``export`` bucket (10 an hour) instead.
REPORTS_PER_MINUTE = 6
#: Pages one PDF packet can have; above it 422 ``packet_too_large``.
MAX_PDF_PAGES = 400
#: The provenance budget of one report (P0.2 ``collector.limit_for``).
REPORT_PROVENANCE_BYTES = 6 * 1024 * 1024
