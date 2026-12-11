#!/usr/bin/env python
"""Grade pending community picks whose events are final.

    python scripts/grade_picks.py            # grade and save
    python scripts/grade_picks.py --dry-run  # report what would happen, save nothing
    python scripts/grade_picks.py --as-of=2026-06-15T18:00:00Z  # grade as of that moment

There is no background worker in this build: picks are otherwise graded when someone
reads the community (at most once per ODDVEX_COMMUNITY_GRADE_MIN_SECONDS). This script is
what a future cron job or worker would run. It grades with the same function as the API
and the bet tracker's auto-settlement (quant.grade_leg), is idempotent, and is safe to
run while the API is serving requests. It runs whether or not the `community` flag is on.

A graded pick creates one in-app `pick_graded` notification for its author. Nothing here
sends push, email or SMS.

``--as-of=<timestamp>`` (ISO 8601 with a UTC offset or Z; ``--as-of <timestamp>`` works
too) grades as if it were that moment: the provider's clock is fixed there, so which
events are final does not depend on when the script runs. Tests use it together with
``scripts/seed_demo.py --as-of``. A timestamp without an offset, or one that does not
parse, is refused (exit code 2). When ODDVEX_ENV=production --as-of is refused: a
production run uses the real clock.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import UTC, datetime

from oddvex_api.community.service import grade_due_picks
from oddvex_api.config import Settings, get_settings
from oddvex_api.db import make_engine, make_session_factory
from oddvex_api.main import build_provider
from oddvex_api.providers import SportsDataProvider

#: Stops a run that keeps finding work, which would mean grading is not making progress.
MAX_PASSES = 200


def run(
    settings: Settings,
    provider: SportsDataProvider | None = None,
    dry_run: bool = False,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, int]:
    """Grade until a pass grades nothing new. Each pass is one transaction.

    Without a ``provider`` one is built from the settings, with ``clock`` as its clock
    (the real clock when ``None``). A given ``provider`` keeps its own clock.
    """
    provider = provider or build_provider(settings, clock=clock)
    engine = make_engine(settings.database_url)
    totals = {"passes": 0, "checked": 0, "graded": 0, "voided": 0}
    try:
        with make_session_factory(engine)() as session:
            for _ in range(MAX_PASSES):
                result = grade_due_picks(session, provider, provider.now())
                totals["passes"] += 1
                totals["checked"] = max(totals["checked"], result.checked)
                totals["graded"] += result.graded
                totals["voided"] += result.voided
                if dry_run:
                    session.rollback()
                    break
                session.commit()
                if not (result.graded or result.voided):
                    break
    finally:
        engine.dispose()
    return totals


def parse_as_of(argv: list[str]) -> datetime | None:
    """The moment given with ``--as-of=T`` or ``--as-of T``, in UTC; ``None`` without it.

    Raises ``ValueError`` (one line) for a missing value, a value that is not an ISO 8601
    timestamp, or a timestamp without a UTC offset.
    """
    for index, arg in enumerate(argv):
        if arg == "--as-of":
            if index + 1 >= len(argv):
                raise ValueError("--as-of needs a value, e.g. --as-of=2026-06-15T18:00:00Z")
            value = argv[index + 1]
        elif arg.startswith("--as-of="):
            value = arg.removeprefix("--as-of=")
        else:
            continue
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            raise ValueError(
                f"--as-of {value!r} is not an ISO 8601 timestamp, e.g. 2026-06-15T18:00:00Z"
            ) from None
        if moment.utcoffset() is None:
            raise ValueError(
                f"--as-of {value!r} has no UTC offset; add one, e.g. 2026-06-15T18:00:00Z"
            )
        return moment.astimezone(UTC)
    return None


def _fixed(moment: datetime) -> Callable[[], datetime]:
    return lambda: moment


def main(argv: list[str]) -> int:
    try:
        as_of = parse_as_of(argv)
    except ValueError as error:
        print(f"Refusing to grade: {error}.", file=sys.stderr)
        return 2
    settings = get_settings()
    if settings.is_production and as_of is not None:
        print(
            "Refusing --as-of when ODDVEX_ENV=production: a production run uses the real clock.",
            file=sys.stderr,
        )
        return 2
    dry_run = "--dry-run" in argv
    totals = run(settings, dry_run=dry_run, clock=None if as_of is None else _fixed(as_of))
    if as_of is not None:
        print(f"Clock set with --as-of: {as_of.isoformat()}.")
    prefix = "Dry run, nothing saved: " if dry_run else ""
    print(
        f"{prefix}{totals['checked']} started event(s) with pending picks checked, "
        f"{totals['graded']} graded, {totals['voided']} voided."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
