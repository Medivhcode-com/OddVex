"""``--as-of`` on scripts/seed_demo.py and scripts/grade_picks.py: a fixed clock for a run.

The synthetic world follows the clock (which games are final, which are upcoming), so
two runs on the wall clock can see different worlds. With ``--as-of`` both scripts run
as of one moment. These tests use fixed moments, never the wall clock.
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from oddvex_api.config import Settings
from oddvex_api.db import (
    Base,
    Bet,
    CommunityPick,
    User,
    make_engine,
    make_session_factory,
)
from oddvex_api.providers import SyntheticProvider

API_ROOT = Path(__file__).resolve().parents[1]
SEED = str(API_ROOT / "scripts" / "seed_demo.py")
GRADE = str(API_ROOT / "scripts" / "grade_picks.py")
SYNTHETIC_SEED = Settings.model_fields["synthetic_seed"].default
T0 = datetime(2026, 6, 15, 18, 0, tzinfo=UTC)
AS_OF_REFUSED = "Refusing --as-of when ODDVEX_ENV=production"


def _env(tmp_path: Path, env: str = "development") -> dict[str, str]:
    return {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'clock.db'}",
        "ODDVEX_ENV": env,
        "ODDVEX_JWT_SECRET": "k" * 48,
        # Stated, not inherited, so the in-process provider below is the same world.
        "ODDVEX_SYNTHETIC_SEED": str(SYNTHETIC_SEED),
        "PATH": "/usr/bin:/bin",
    }


def _run(tmp_path: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args], cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )


def _counts(url: str) -> tuple[int, int, int]:
    engine = make_engine(url)
    try:
        with make_session_factory(engine)() as db:
            return tuple(  # type: ignore[return-value]
                db.scalar(select(func.count()).select_from(model)) or 0
                for model in (User, Bet, CommunityPick)
            )
    finally:
        engine.dispose()


def _world(at: datetime) -> SyntheticProvider:
    return SyntheticProvider(seed=SYNTHETIC_SEED, clock=lambda: at)


def _pending(db: Session) -> dict[str, str]:
    """Pending community picks: pick id to event id."""
    return {
        pick.id: pick.event_id
        for pick in db.scalars(select(CommunityPick).where(CommunityPick.status == "pending"))
    }


def _empty_database(env: dict[str, str]) -> str:
    url = env["DATABASE_URL"]
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    return url


def test_both_scripts_refuse_as_of_in_production(tmp_path: Path) -> None:
    env = _env(tmp_path, "production")
    url = _empty_database(env)
    runs = [
        _run(tmp_path, env, SEED, f"--as-of={T0.isoformat()}"),
        # Not even with --allow-production: a production run uses the real clock.
        _run(tmp_path, env, SEED, "--allow-production", "--as-of", "2026-06-15T18:00:00Z"),
        _run(tmp_path, env, GRADE, "--as-of=2026-06-15T18:00:00Z"),
    ]
    for result in runs:
        assert result.returncode == 2, (result.args, result.stdout, result.stderr)
        assert AS_OF_REFUSED in result.stderr, result.stderr
        assert len(result.stderr.strip().splitlines()) == 1, result.stderr
    assert _counts(url) == (0, 0, 0)  # no user, no bet, no pick


def test_a_timestamp_without_an_offset_or_that_does_not_parse_is_refused(
    tmp_path: Path,
) -> None:
    env = _env(tmp_path)
    url = _empty_database(env)
    cases = [
        (SEED, ("--as-of=2026-06-15T18:00:00",), "no UTC offset"),
        (SEED, ("--as-of", "yesterday"), "not an ISO 8601 timestamp"),
        (GRADE, ("--as-of", "2026-06-15T18:00:00"), "no UTC offset"),
        (GRADE, ("--as-of=2026-13-45T25:00:00Z",), "not an ISO 8601 timestamp"),
    ]
    for script, args, message in cases:
        result = _run(tmp_path, env, script, *args)
        assert result.returncode == 2, (args, result.stdout, result.stderr)
        assert message in result.stderr, result.stderr
        assert len(result.stderr.strip().splitlines()) == 1, result.stderr
        assert result.stdout == ""
    assert _counts(url) == (0, 0, 0)


def _graded(stdout: str) -> tuple[int, int]:
    match = re.search(r"(\d+) graded, (\d+) voided\.", stdout)
    assert match, stdout
    return int(match[1]), int(match[2])


def test_both_scripts_run_as_of_the_given_moment(tmp_path: Path) -> None:
    env = _env(tmp_path)
    url = env["DATABASE_URL"]
    seeded = _run(tmp_path, env, SEED, "--with-community", f"--as-of={T0.isoformat()}")
    assert seeded.returncode == 0, seeded.stderr
    assert "44 bet(s) created" in seeded.stdout

    # The four demo-auto bets are on the four most recently started finals at T0.
    world = _world(T0)
    finals = sorted(
        (e for e in world.list_events(status="final") if e.start_time <= T0),
        key=lambda e: (e.start_time, e.id),
        reverse=True,
    )
    first, second, third, fourth = (e.id for e in finals[:4])
    engine = make_engine(url)
    with make_session_factory(engine)() as db:
        auto = {
            bet.external_bet_id: [leg.event_id for leg in bet.legs]
            for bet in db.scalars(select(Bet).where(Bet.external_bet_id.like("demo-auto-%")))
        }
        pending = _pending(db)
        graded_before = db.scalar(
            select(func.count()).select_from(CommunityPick).where(CommunityPick.status == "graded")
        )
    assert auto == {
        "demo-auto-01": [first],
        "demo-auto-02": [second],
        "demo-auto-03": [third],
        "demo-auto-04": [fourth, first],
    }
    assert pending  # upcoming picks, not gradeable at T0

    # Right after seeding at T0 there is nothing left to grade at T0.
    at_t0 = _run(tmp_path, env, GRADE, f"--as-of={T0.isoformat()}")
    assert at_t0.returncode == 0, at_t0.stderr
    assert "0 graded, 0 voided" in at_t0.stdout
    with make_session_factory(engine)() as db:
        assert _pending(db) == pending

    # T1: the first five-minute step after T0 at which an event with a pending pick is final.
    t1, finished = T0, ""
    while not finished:
        t1 += timedelta(minutes=5)
        assert t1 - T0 < timedelta(days=3), "no pending pick's event finishes in three days"
        later = _world(t1)
        finished = next(
            (
                event_id
                for event_id in sorted(set(pending.values()))
                if (event := later.get_event(event_id)) is not None and event.status == "final"
            ),
            "",
        )
    at_t1 = _run(tmp_path, env, GRADE, f"--as-of={t1.isoformat()}")
    assert at_t1.returncode == 0, at_t1.stderr
    graded, voided = _graded(at_t1.stdout)
    assert graded >= 1 and voided == 0, at_t1.stdout
    with make_session_factory(engine)() as db:
        statuses = {pick.id: pick.status for pick in db.scalars(select(CommunityPick))}
    engine.dispose()
    assert sum(status == "graded" for status in statuses.values()) == (graded_before or 0) + graded
    on_finished = [pick_id for pick_id, event_id in pending.items() if event_id == finished]
    assert on_finished and all(statuses[pick_id] == "graded" for pick_id in on_finished)
    assert "Clock set with --as-of: 2026-06-15T18:00:00+00:00." in seeded.stdout
    assert f"Clock set with --as-of: {t1.isoformat()}." in at_t1.stdout
