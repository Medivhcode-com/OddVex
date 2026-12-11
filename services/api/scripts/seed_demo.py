#!/usr/bin/env python
"""Create the demo account, its sample bets, alert rules and notifications. Safe to run
more than once.

    python scripts/seed_demo.py

Login: demo@oddvex.test / value of ODDVEX_DEMO_PASSWORD (dev default: oddvex-demo-2026).
The demo user's email counts as verified.

An administrator, admin@oddvex.test (same password), is created only when
ODDVEX_ADMIN_EMAILS lists that address. Without it no administrator is created:

    ODDVEX_ADMIN_EMAILS=admin@oddvex.test python scripts/seed_demo.py

The admin role only goes to a verified address, so the seed marks that address verified.
For a real administrator use scripts/bootstrap_admin.py, not this script.

Community demo data (fictional profiles with picks, comments, follows and likes, and a
public profile ``demo_bettor`` for the demo user) is added when the ``community`` flag is
on in the target database. ``--with-community`` turns the ``community`` and
``community_leaderboard`` flags on in that database first:

    python scripts/seed_demo.py --with-community

``--as-of=<timestamp>`` (ISO 8601 with a UTC offset or Z; ``--as-of <timestamp>`` works
too) runs the seed as if it were that moment: it is the seed's "now" and the synthetic
provider's clock, so the same timestamp always gives the same synthetic world (which
events are final, which are upcoming). Tests use it to make runs reproducible:

    python scripts/seed_demo.py --with-community --as-of=2026-06-15T18:00:00Z

A timestamp without an offset, or one that does not parse, is refused (exit code 2).

Refuses to run when ODDVEX_ENV=production unless --allow-production is passed. In
production --as-of is always refused, even with --allow-production: a production run
uses the real clock.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime

from sqlalchemy import func, select

from oddvex_api.config import get_settings
from oddvex_api.db import (
    AlertRule,
    Base,
    CommunityPick,
    CommunityProfile,
    Notification,
    User,
    make_engine,
    make_session_factory,
)
from oddvex_api.flags import service as flags
from oddvex_api.main import build_provider
from oddvex_api.seed import DEMO_ADMIN_EMAIL, DEMO_EMAIL, seed_demo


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


def main(argv: list[str]) -> int:
    try:
        as_of = parse_as_of(argv)
    except ValueError as error:
        print(f"Refusing to seed: {error}.", file=sys.stderr)
        return 2
    settings = get_settings()
    if settings.is_production and as_of is not None:
        print(
            "Refusing --as-of when ODDVEX_ENV=production: a production run uses the real clock.",
            file=sys.stderr,
        )
        return 2
    if settings.is_production and "--allow-production" not in argv:
        print("Refusing to seed demo data when ODDVEX_ENV=production.", file=sys.stderr)
        return 2
    engine = make_engine(settings.database_url)
    if settings.should_auto_create_tables:
        Base.metadata.create_all(engine)
    with make_session_factory(engine)() as session:
        now = as_of or datetime.now(UTC)
        # Same seed as the app, so the gradeable demo bets point at events the API serves.
        provider = build_provider(settings, clock=lambda: now)
        created = seed_demo(
            session,
            settings.demo_password,
            now,
            provider=provider,
            settings=settings,
            with_community="--with-community" in argv,
        )
        community_on = flags.is_enabled(session, "community", settings)
        profiles = session.scalar(select(func.count()).select_from(CommunityProfile))
        picks = session.scalar(select(func.count()).select_from(CommunityPick))
        graded = session.scalar(
            select(func.count()).select_from(CommunityPick).where(CommunityPick.status == "graded")
        )
        user_id = session.scalar(select(User.id).where(User.email == DEMO_EMAIL))
        alerts = session.scalar(
            select(func.count()).select_from(AlertRule).where(AlertRule.user_id == user_id)
        )
        notifications = session.scalar(
            select(func.count()).select_from(Notification).where(Notification.user_id == user_id)
        )
        admin_role = session.scalar(select(User.role).where(User.email == DEMO_ADMIN_EMAIL))
    if as_of is not None:
        print(f"Clock set with --as-of: {as_of.isoformat()}.")
    print(f"Demo user {DEMO_EMAIL} ready; {created} bet(s) created this run.")
    print(f"The demo user has {alerts} alert rule(s) and {notifications} notification(s).")
    if community_on:
        print(
            f"Community: {profiles} profile(s) (fictional, plus the demo user), {picks} pick(s), "
            f"{graded} graded. "
            "The demo user's handle is demo_bettor."
        )
    else:
        print("Community flag is off: no community data (pass --with-community to add it).")
    if DEMO_ADMIN_EMAIL in settings.admin_email_set and admin_role == "admin":
        print(f"Admin user {DEMO_ADMIN_EMAIL} ready (role: {admin_role}).")
    elif DEMO_ADMIN_EMAIL in settings.admin_email_set:
        print(
            f"{DEMO_ADMIN_EMAIL} already has an account whose address is not verified. In "
            "production the seed leaves such an account alone: it was not made an "
            "administrator. Use scripts/bootstrap_admin.py for a real administrator."
        )
    else:
        print(f"No admin user created: add {DEMO_ADMIN_EMAIL} to ODDVEX_ADMIN_EMAILS to get one.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
