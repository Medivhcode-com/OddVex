# Synthetic fixtures

Everything in this directory is **synthetic**. The teams, players, sportsbooks,
scores, prices and statistics are invented and do not describe any real
organisation, person, game or market.

These files are sample payloads in a made-up "vendor wire format" (camelCase
keys, string prices, vendor enumerations). They are consumed by the contract
tests in `services/api/tests/test_provider_contract.py`, which pin how
`services/api/src/oddvex_api/providers/normalize.py` translates raw provider
payloads into OddVex's canonical models.

| File | Contents |
| --- | --- |
| `events.sample.json` | Three events: scheduled, in progress, final (3-way soccer) |
| `odds_snapshots.sample.json` | Moneyline / spread / total quotes incl. suspended and off-the-board books |
| `player_game_log.sample.json` | One fictional player's recent stat lines |
| `invalid_payloads.sample.json` | Payloads the adapter must reject |
| `sync_inbox/scenarios.json` | Sync inbox (F02): import pages, hand actions and the exceptions each scenario must raise (`services/api/tests/test_sync_inbox.py`) |
| `trend_stress_logs.sample.json` | One seeded 40-game log per league with the optional `overtime` marker, for the trend stress test (F10) |
| `bet_tags/*.json`, `bet_tags/csv_expected.csv` | Bet tags (F15): the results account and its expected rows, the bulk-rule account (with decoys) and the bets each rule tags, and the CSV account written through every writer with its expected export, bet ids replaced by fixture references (`services/api/tests/test_bet_tags_*.py`) |

The Leak Report (F03) needs no file here: its synthetic world (fictional games, books, hand-written quotes
captured into the archive, and twelve bets of a fixture account) is built in code in
`services/api/tests/leak_support.py`, and every expected figure in `services/api/tests/test_leak_report.py` is
worked by hand from it.

Do not put real provider responses, credentials or personal data here.
