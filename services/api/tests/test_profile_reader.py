"""P0.4 server-side readers and the quiet and plan writers.

``suppression_state`` is what the suppression hook (P0.6) calls; ``set_quiet`` and
``set_plan_mode`` are what F11 and F23 call. Quiet Mode has one slot per source, so the
sequences below (the user's own break and a plan's quiet overlapping in either order)
never lose one to the other. Every time is passed in; nothing reads a clock.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import fields
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from oddvex_api.db import ProfileSettings, User
from oddvex_api.profile import service
from oddvex_api.profile.reader import (
    NOT_QUIET,
    SuppressionState,
    profile_books,
    suppression_state,
    user_state,
)

from .conftest import FROZEN_NOW, auth_headers
from .profile_support import enable_profile

T = FROZEN_NOW
HOUR = timedelta(hours=1)


@pytest.fixture
def world(app: FastAPI, client: TestClient) -> Iterator[tuple[FastAPI, Session, str, TestClient]]:
    headers = auth_headers(client)
    enable_profile(app)
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    client.headers.update(headers)
    with app.state.session_factory() as db:
        yield app, db, user_id, client


def quiet(db: Session, user_id: str, on: bool, source: str, now: datetime, until=None):  # type: ignore[no-untyped-def]
    state = service.set_quiet(db, user_id, on=on, source=source, now=now, until=until)  # type: ignore[arg-type]
    db.commit()
    return state


def test_the_reader_signature_p0_6_builds_against() -> None:
    assert [f.name for f in fields(SuppressionState)] == [
        "quiet",
        "quiet_source",
        "quiet_since",
        "quiet_until",
        "plan_mode",
    ]
    assert SuppressionState(False, None, None, None, "off") == NOT_QUIET
    assert NOT_QUIET.suppressed is False
    assert SuppressionState(True, "plan", T, None, "on").suppressed is True
    # Plan Mode alone never suppresses.
    assert SuppressionState(False, None, None, None, "on").suppressed is False


def test_a_user_with_no_row_and_an_id_that_does_not_exist_are_not_quiet(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    _, db, user_id, _ = world
    assert suppression_state(db, user_id, T) == NOT_QUIET
    assert suppression_state(db, "0" * 32, T) == NOT_QUIET
    with pytest.raises(ValueError, match="timezone-aware"):
        suppression_state(db, user_id, T.replace(tzinfo=None))


def test_a_plan_quiet_does_not_end_the_users_own_break(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    """The user starts a break with no end; later a plan starts a quiet that ends in an
    hour. After the plan's end the user is still quiet: they never ended their break."""
    _, db, user_id, client = world
    quiet(db, user_id, True, "user", T)
    state = quiet(db, user_id, True, "plan", T + HOUR, until=T + 2 * HOUR)
    # Both in effect: the user's own is named, and there is no end.
    assert state == SuppressionState(True, "user", T, None, "off")
    after_plan_end = suppression_state(db, user_id, T + 3 * HOUR)
    assert after_plan_end == SuppressionState(True, "user", T, None, "off")
    assert after_plan_end.suppressed is True
    # The plan's caller ending its quiet early changes nothing for the user either.
    assert quiet(db, user_id, False, "plan", T + timedelta(minutes=90)).quiet is True
    # Only the user ending their own break ends it.
    assert quiet(db, user_id, False, "user", T + 4 * HOUR) == NOT_QUIET
    assert client.get("/v1/me/profile").json()["quiet"] == {
        "on": False,
        "source": None,
        "since": None,
        "until": None,
    }


def test_the_user_ending_their_break_does_not_end_a_plan_quiet(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    """A plan starts a quiet until T+2h; the user starts and then ends a break of their
    own inside it. The plan's quiet still holds until its own end."""
    _, db, user_id, _ = world
    quiet(db, user_id, True, "plan", T, until=T + 2 * HOUR)
    quiet(db, user_id, True, "user", T + HOUR / 2)
    assert suppression_state(db, user_id, T + HOUR) == SuppressionState(
        True, "user", T, None, "off"
    )
    after_user_off = quiet(db, user_id, False, "user", T + HOUR)
    assert after_user_off == SuppressionState(True, "plan", T, T + 2 * HOUR, "off")
    assert suppression_state(db, user_id, T + 2 * HOUR - timedelta(seconds=1)).quiet is True
    assert suppression_state(db, user_id, T + 2 * HOUR) == NOT_QUIET


def test_two_quiets_with_ends_report_the_later_end_and_the_earlier_start(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    _, db, user_id, _ = world
    quiet(db, user_id, True, "plan", T, until=T + 3 * HOUR)
    quiet(db, user_id, True, "user", T + HOUR, until=T + 2 * HOUR)
    assert suppression_state(db, user_id, T + HOUR) == SuppressionState(
        True, "user", T, T + 3 * HOUR, "off"
    )
    # Once the user's has ended, the plan's is what is left.
    assert suppression_state(db, user_id, T + 2 * HOUR) == SuppressionState(
        True, "plan", T, T + 3 * HOUR, "off"
    )


def test_a_quiet_start_is_kept_while_it_runs_and_reset_after_it_ended(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    _, db, user_id, _ = world
    quiet(db, user_id, True, "user", T, until=T + HOUR)
    # Extended while still running: the start stays.
    assert quiet(db, user_id, True, "user", T + HOUR / 2, until=T + 3 * HOUR).quiet_since == T
    # Started again after it ended by itself: a new start.
    restarted = quiet(db, user_id, True, "user", T + 5 * HOUR)
    assert restarted == SuppressionState(True, "user", T + 5 * HOUR, None, "off")
    version = db.scalar(select(ProfileSettings.version))
    # The same call again changes nothing and writes nothing.
    assert quiet(db, user_id, True, "user", T + 6 * HOUR) == restarted
    assert db.scalar(select(ProfileSettings.version)) == version


def test_set_quiet_refuses_bad_arguments_and_writes_nothing(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    _, db, user_id, _ = world
    naive = T.replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        service.set_quiet(db, user_id, on=True, source="user", now=naive)
    with pytest.raises(ValueError, match="later than now"):
        service.set_quiet(db, user_id, on=True, source="user", now=T, until=T)
    with pytest.raises(ValueError, match="later than now"):
        service.set_quiet(db, user_id, on=True, source="plan", now=T, until=T - HOUR)
    with pytest.raises(ValueError, match="timezone-aware"):
        service.set_quiet(db, user_id, on=True, source="plan", now=T, until=naive + HOUR)
    with pytest.raises(ValueError, match="only for on=True"):
        service.set_quiet(db, user_id, on=False, source="user", now=T, until=T + HOUR)
    with pytest.raises(ValueError, match="unknown quiet source"):
        service.set_quiet(db, user_id, on=True, source="admin", now=T)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown plan mode"):
        service.set_plan_mode(db, user_id, mode="paused", now=T)  # type: ignore[arg-type]
    with pytest.raises(service.ProfileOwnerMissing):
        service.set_quiet(db, "0" * 32, on=True, source="user", now=T)
    db.rollback()
    assert db.scalar(select(func.count()).select_from(ProfileSettings)) == 0
    # Ending a quiet that was never started creates no row either.
    assert quiet(db, user_id, False, "user", T) == NOT_QUIET
    assert db.scalar(select(func.count()).select_from(ProfileSettings)) == 0


def test_plan_mode_is_stored_and_does_not_suppress_by_itself(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    _, db, user_id, client = world
    state = service.set_plan_mode(db, user_id, mode="on", now=T)
    db.commit()
    assert state == SuppressionState(False, None, None, None, "on")
    assert state.suppressed is False
    document = client.get("/v1/me/profile").json()
    assert document["plan_mode"] == "on" and document["quiet"]["on"] is False
    assert document["version"] == 1
    # Plan Mode silences by starting a quiet of its own.
    assert quiet(db, user_id, True, "plan", T, until=T + HOUR).suppressed is True
    service.set_plan_mode(db, user_id, mode="off", now=T)
    db.commit()
    assert suppression_state(db, user_id, T) == SuppressionState(True, "plan", T, T + HOUR, "off")


def test_the_writers_bump_the_version_the_clients_compare(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    _, db, user_id, client = world
    assert client.patch("/v1/me/profile", json={"state": "NJ"}).json()["version"] == 1
    quiet(db, user_id, True, "user", T)
    after = client.get("/v1/me/profile").json()
    assert after["version"] == 2 and after["state"] == "NJ" and after["quiet"]["on"] is True
    # A client's write keeps the quiet: the two never share a column.
    changed = client.patch("/v1/me/profile", json={"odds_format": "decimal"}).json()
    assert changed["version"] == 3 and changed["quiet"] == after["quiet"]


def test_readers_answer_nothing_while_the_flag_is_off(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    """A state or a book list the user can no longer see or change must not keep deciding
    what is shown. A stored quiet is still reported: switching a settings flag off does
    not lift a break."""
    app, db, user_id, client = world
    client.patch("/v1/me/profile", json={"state": "NJ", "books_held": ["summit", "kestrel"]})
    quiet(db, user_id, True, "user", T)
    assert user_state(db, user_id) == "NJ"
    assert profile_books(db, app.state.provider, user_id) == ["summit", "kestrel"]
    enable_profile(app, False)
    assert user_state(db, user_id) is None
    assert profile_books(db, app.state.provider, user_id) == []
    assert suppression_state(db, user_id, T) == SuppressionState(True, "user", T, None, "off")
    enable_profile(app)
    assert user_state(db, user_id) == "NJ"


def test_the_state_reader_hides_for_anything_it_does_not_know(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    app, db, user_id, client = world
    assert user_state(db, user_id) is None and user_state(db, "0" * 32) is None
    assert profile_books(db, app.state.provider, user_id) == []
    client.patch("/v1/me/profile", json={"state": "NJ"})
    assert user_state(db, user_id) == "NJ"
    # A value a later build stored and this one does not know: hide, and the route
    # answers the default (for the odds format: not chosen) instead of failing.
    db.execute(ProfileSettings.__table__.update().values(state="ZZ", odds_format="fractional"))
    db.commit()
    assert user_state(db, user_id) is None
    document = client.get("/v1/me/profile").json()
    assert document["state"] == "unknown" and document["odds_format"] is None


def test_reads_take_one_query_and_write_nothing(
    world: tuple[FastAPI, Session, str, TestClient],
) -> None:
    app, db, user_id, _ = world
    quiet(db, user_id, True, "user", T)
    statements: list[str] = []
    from sqlalchemy import event

    def record(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        statements.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", record)
    try:
        suppression_state(db, user_id, T)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", record)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1 and "profile_settings" in selects[0]
    assert not [s for s in statements if s.lstrip().upper().startswith(("INSERT", "UPDATE"))]
    assert db.get(User, user_id) is not None


def test_quiet_slots_agree_with_state_of() -> None:
    """F11: ``quiet_slots_in_effect`` and ``state_of`` apply the same rule. Over every
    combination of the two slots (off, on with no end, on with an end that has passed, on
    with an end still ahead), a slot list is non-empty exactly when ``state_of`` reads
    quiet, and its first slot is ``quiet_source``."""
    from itertools import product

    from oddvex_api.profile.reader import quiet_slots_in_effect, state_of

    cases = {
        "off": (False, None, None),
        "open": (True, T - HOUR, None),
        "ended": (True, T - 2 * HOUR, T - HOUR),
        "ahead": (True, T - HOUR, T + HOUR),
        "ends_now": (True, T - HOUR, T),
    }
    in_effect = {"off": False, "open": True, "ended": False, "ahead": True, "ends_now": False}
    seen = 0
    for user_case, plan_case in product(cases, repeat=2):
        row = ProfileSettings(user_id="u", plan_mode="off")
        for source, case in (("user", user_case), ("plan", plan_case)):
            on, since, until = cases[case]
            setattr(row, f"quiet_{source}_on", on)
            setattr(row, f"quiet_{source}_since", since)
            setattr(row, f"quiet_{source}_until", until)
        slots = quiet_slots_in_effect(row, T)
        state = state_of(row, T)
        expected = tuple(s for s, c in (("user", user_case), ("plan", plan_case)) if in_effect[c])
        assert slots == expected, (user_case, plan_case)
        assert bool(slots) == state.quiet, (user_case, plan_case)
        assert (slots[0] if slots else None) == state.quiet_source, (user_case, plan_case)
        seen += 1
    assert seen == len(cases) ** 2
    assert quiet_slots_in_effect(None, T) == ()
    with pytest.raises(ValueError):
        quiet_slots_in_effect(None, T.replace(tzinfo=None))
