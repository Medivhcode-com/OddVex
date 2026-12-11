#!/usr/bin/env python
"""Build the open scorecards (F12) from the snapshot archive: at most one game a pass.

    python scripts/build_scorecards.py

The worker container runs this every 120 s, after ``capture_snapshots.py``
(``infrastructure/hostinger/compose.yaml``). While the ``open_scorecards`` flag is off it
reads that one flag, writes nothing and exits 0; while ``snapshot_archive`` is off it
writes nothing either. With the archive's retention under 4 days it exits 2 and writes
nothing. When the archive's last two odds captures were more than half of
``ODDVEX_SNAPSHOT_MAX_GAP_SECONDS`` apart (420 s by default) the pass builds nothing (exit
0); it builds again after the next shorter interval. When no interval of the last 3 hours
was shorter, no pass has built in that time and it exits 3, so the worker log says
``build_scorecards failed``. The provider is built only after those
checks, so an idle turn loads no replay dataset. It reads only the snapshot archive and the
configured provider's event (synthetic unless set), never a sportsbook, and it does not
import the API application.

Exit status 1 when the method versions disagree, the signal already has its maximum number
of series, or a database error stopped the pass (the failing game is rolled back and tried
again on a later pass).
"""

from __future__ import annotations

import sys

from sqlalchemy.exc import SQLAlchemyError

from oddvex_api.config import Settings, get_settings
from oddvex_api.db import make_engine
from oddvex_api.providers import ReplayProvider, SportsDataProvider, SyntheticProvider
from oddvex_api.providers.replay import PROVIDER_NAME as REPLAY_NAME
from oddvex_api.providers.replay import load_replay_dataset
from oddvex_api.providers.synthetic import PROVIDER_NAME as SYNTHETIC_NAME
from oddvex_api.scorecards.builder import SeriesVersionMismatch, run_pass


def provider_name(settings: Settings) -> str:
    return REPLAY_NAME if settings.data_provider == "replay" else SYNTHETIC_NAME


def make_provider(settings: Settings) -> SportsDataProvider:
    """The configured provider, built as ``oddvex_api.main.build_provider`` builds it (a
    test keeps the two equal); importing the application would cost a worker turn about
    2 s."""
    if settings.data_provider == "replay":
        return ReplayProvider(
            load_replay_dataset(settings.replay_data_path),
            shift_days=settings.replay_shift_days,
            seed=settings.synthetic_seed,
        )
    return SyntheticProvider(seed=settings.synthetic_seed)


def main(argv: list[str]) -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        result = run_pass(
            engine, settings, lambda: make_provider(settings), provider_name(settings)
        )
    except SeriesVersionMismatch as exc:
        print(f"Open scorecards: {exc}; nothing built.", file=sys.stderr)
        return 1
    except AssertionError as exc:
        print(f"Open scorecards: {exc}; nothing written for that game.", file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        print(f"Open scorecards: database error ({type(exc).__name__}).", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(result.line())
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
