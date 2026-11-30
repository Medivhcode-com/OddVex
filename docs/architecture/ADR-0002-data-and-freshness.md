# ADR-0002: Provider contract, synthetic data and freshness

Status: accepted (M1)

- All sports data reaches the app through the `SportsDataProvider` protocol. M1 ships one implementation,
  `SyntheticProvider`: deterministic, seeded, relative to the current time, with fictional names throughout.
- Every record carries provenance (`provider`, `provider_id`, `fetched_at`). API responses expose `data_mode` so the
  UI can label synthetic data on every screen.
- Every price has `last_updated`. The API, not the client, decides `is_stale`, with one rule (`Board.is_stale` in
  `services/api/src/oddvex_api/board.py`) for event markets, prop offers, the best moneyline in event lists and the
  best price used by alerts and community picks. A quote is stale when any of these holds:
  1. it has no timestamp;
  2. its timestamp is more than 60 s in the future (`MAX_CLOCK_SKEW_SECONDS` in `providers/base.py`);
  3. it is older than the threshold for the event's status (`ODDVEX_STALE_LIVE_SECONDS`, default 120 s, for a live
     game; `ODDVEX_STALE_PREGAME_SECONDS`, default 900 s, otherwise);
  4. the game is live and the quote was made before the latest score change. A price from before a score change is
     a price for another game state.

  Stale, suspended and unavailable prices are still listed, with `is_stale` set, but are excluded from best-price
  marks and consensus.
- Rule 4 needs the provider to report when the score last changed: the field `Event.score_updated_at`
  (`providers/base.py`; `scoreUpdatedAt` in a vendor payload, read by `providers/normalize.py`). The synthetic
  provider sets it. Where it is missing, only rules 1 to 3 apply, and a live price made before a score change keeps
  counting for up to the live threshold. So a live vendor feed must supply `score_updated_at`, or the live threshold
  must be lowered for that feed, before its live prices are compared or used in a consensus.
- In M1 canonical sports entities are served from the provider and not persisted. User data (accounts, bets, sync
  connections, audit log) is persisted in PostgreSQL (SQLite in tests and local development).
- Connecting a real provider is a new adapter plus a persistence/ingestion job. It needs a signed data licence and
  Founder approval. See `docs/research/DATA_PROVIDER_EVALUATION.md`.
- PostgreSQL is the only datastore. Redis and ClickHouse are deferred until measured load requires them. Caching
  sits behind a small protocol with an in-memory implementation.

## Amendment, 2026-11-26: the snapshot archive (P0.1, MED-72)

Market data is now persisted, behind the `snapshot_archive` flag (off by default). `scripts/capture_snapshots.py`
copies what the provider reports into five append-only tables (`snapshot_runs`, `event_snapshots`,
`odds_snapshots`, `prop_snapshots`, `status_snapshots`, migration 0008), keyed on
`(provider, event_id, market, sportsbook_id, captured_at)` for odds and
`(provider, player_id, event_id, market, sportsbook_id, captured_at)` for prop offers, with the provider's own
provenance columns.
`captured_at` is the provider clock. Prop offers are captured only together with the odds capture of the same pass
and only for the games that capture holds, so an offer row always has its game's event row of the same capture
beside it. The live board still reads the provider directly; the archive is read only
when a time T is asked for, through `ArchiveView`, a read-only `SportsDataProvider` that answers from rows captured
at or before T. Staleness as of T is judged by the same `Board.is_stale` rule, with the thresholds stored on the
capture run, so a later change of `ODDVEX_STALE_*_SECONDS` does not rewrite history. Rows are never updated; the only
deletion is the retention prune (7 days at full resolution; 400 days for each game's first, closing and last
captures and at most six captures per game that stored bets point at; a game's rows leave together, so a kept
capture is always whole). The prune records how far it will go before it deletes anything and removes a game's
rows in one transaction, and a read checks afterwards that no prune changed the rows under it, so an answer given
beside a running prune, or after one was cut short, is never built from a capture without its quotes. On PostgreSQL the same job rebuilds archive indexes the prune has left mostly empty, so
the files stay within a stated factor of the data. Details, storage bounds and limits: `docs/features/p0-1.md`.

## Amendment, 2026-11-28: six data feeds beside the sports provider (P0.5, MED-76)

New data other than the sports schedule and prices arrives only through six read-only protocols in
`services/api/src/oddvex_api/providers/feeds/`: lineups and news, live box scores, sportsbook house rules, state
market catalogs (with sportsbook licensing by state), exchange contract prices and fees, and venue legal status by
state. Each record extends `ProviderRecord` with `source`, `source_ref` and `as_of`, and each interface states what
"unknown" looks like; the state-dependent lookups answer `unknown` (not permitted) for any state or key they do not
list. Every provider is handed out inside a guard that cleans keys and states on the way in and, on the way out,
validates every record again against its model (so a record built without validation meets the same rules and caps)
and refuses an answer that breaks the contract, including a known state answer for a state the catalog does not list
and a known venue status for a venue the registry does not list. Every field of a record has a size limit that the
record enforces (text length without control characters, number ranges, decimals kept with a fixed number of places,
plain UTC times; `providers/feeds/common.py`, `Bound`), so the guard enforces it for every provider too; a record
model with a field without one cannot be defined. The only way to obtain the feeds is
`providers/feeds/access.py` (`FeedsDep`, `feeds_for`), behind the `data_feeds` flag (off by default): off, or with any
sports provider other than the synthetic one, every feed knows nothing. Only synthetic fixtures exist; a licensed
provider is a new implementation of the same protocol and must pass `tests/feed_contracts.py`. Nothing is stored by
this change. Details: `docs/features/p0-5.md`.
