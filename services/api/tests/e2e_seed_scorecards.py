"""Seed the end-to-end database with one open scorecard series (F12).

``python tests/e2e_seed_scorecards.py <sqlite file>``, run by ``apps/web/e2e/start-api.sh``
after the demo seed. It writes the synthetic series of ``scorecard_support.fixture_series``
(64 records over 34 games, every figure shown) for the ``synthetic`` provider, with two of
the synthetic provider's NBA teams, through the builder's own writer. It does not touch the
``open_scorecards`` flag, which stays off until the scorecard spec turns it on. Everything is
synthetic; no provider is called.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy.orm import Session  # noqa: E402

from oddvex_api.db import make_engine  # noqa: E402
from tests.scorecard_support import fixture_series  # noqa: E402

TEAMS = ("team_nba_hct", "team_nba_irv")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    engine = make_engine(f"sqlite:///{argv[0]}")
    try:
        with Session(engine) as session:
            series = fixture_series(session, "synthetic", TEAMS)
            print(f"scorecards: series {series.id} seeded")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
