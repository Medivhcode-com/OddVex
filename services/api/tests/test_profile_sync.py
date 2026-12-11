"""P0.4, the "Done when" line: a change on one client appears on the other.

The server holds the profile; a client sees a change on its next read. So the line is
proved by two sessions of one user on two application instances that share only the
database (``profile_support.Sync``). Nothing here reads a clock or waits.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient

from oddvex_api.profile import service
from oddvex_api.profile.catalog import DISPLAY_MODES
from oddvex_api.profile.reader import suppression_state
from oddvex_api.profile.update import ProfileSettingsUpdate  # the published body (F06)

from .conftest import FROZEN_NOW, AppFactory
from .profile_support import EMAIL, Sync, enable_profile, login
from .profile_support import sync as sync  # the fixture

#: Field, the value it has before the change, the value it is changed to. Every value
#: that is changed to differs from the default, so a route that answered the defaults
#: could not pass. The last two rows put the unit size back and clear it. The odds
#: format starts as null (not chosen); a choice cannot be undone, so the second
#: direction finds it at `american` (see AFTER_FIRST_PASS).
CHANGES: list[tuple[str, Any, Any]] = [
    ("state", "unknown", "NJ"),
    ("books_held", [], ["northline", "summit"]),
    ("odds_format", None, "implied_probability"),
    ("unit_size", None, 25.5),
    ("unit_size", 25.5, None),
    ("state", "NJ", "unknown"),
    # F06 Dollar View (its flag is on in the test below).
    ("dollar_view", False, True),
    ("dollar_view", True, False),
]


#: What the first direction leaves behind that differs from CHANGES' starting values.
AFTER_FIRST_PASS = {"odds_format": "american"}


def test_a_change_made_in_one_session_is_what_the_other_session_reads(sync: Sync) -> None:
    from .test_dollar_view_done_when import enable_dollar_view

    enable_dollar_view(sync.a.app)
    for writer, reader in (("a", "b"), ("b", "a")):
        for field, before, after in CHANGES:
            seen_before = sync.get(reader)
            if writer == "b":
                before = AFTER_FIRST_PASS.get(field, before)
            assert seen_before[field] == before, (writer, field)
            answer = sync.patch(writer, {field: after})
            assert answer[field] == after, (writer, field)
            assert answer["version"] == seen_before["version"] + 1, (writer, field)
            # The other session, on the other application instance, reads the same
            # document as a whole on its next read: values, version and time.
            assert sync.get(reader) == answer, (writer, field)
        # Put the list and the format back so the second direction starts where the
        # first did.
        sync.patch(writer, {"books_held": [], "odds_format": "american"})


def test_every_profile_field_is_covered_by_the_sync_test() -> None:
    """A field added to the request body, or a second display mode, fails here until the
    test above changes it on one side and reads it on the other."""
    covered = {field for field, _, _ in CHANGES}
    for name in ProfileSettingsUpdate.model_fields:
        if name == "display_mode":
            # One value only, so there is no change to make yet.
            assert len(DISPLAY_MODES) == 1, "add display_mode to CHANGES"
            continue
        assert name in covered, f"{name} is not in CHANGES"


def test_two_sessions_changing_different_fields_both_keep_their_change(sync: Sync) -> None:
    first = sync.patch("a", {"state": "CO"})
    second = sync.patch("b", {"odds_format": "decimal"})
    assert second["version"] == first["version"] + 1
    for side in ("a", "b"):
        document = sync.get(side)
        assert document["state"] == "CO" and document["odds_format"] == "decimal"
        assert document == second


def test_quiet_and_plan_state_written_on_the_server_are_read_by_both_sessions(
    sync: Sync,
) -> None:
    """Quiet and plan state have no client control in this item: F11 and F23 write them
    on the server through the two writers called here. Both sessions read them."""
    now = FROZEN_NOW
    factory = sync.a.app.state.session_factory  # type: ignore[attr-defined]
    with factory() as db:
        service.set_quiet(db, sync.user_id, on=True, source="user", now=now)
        service.set_plan_mode(db, sync.user_id, mode="on", now=now)
        db.commit()
    seen = [sync.get("a"), sync.get("b")]
    assert seen[0] == seen[1]
    assert seen[0]["quiet"] == {
        "on": True,
        "source": "user",
        "since": "2026-03-14T19:30:00Z",
        "until": None,
    }
    assert seen[0]["plan_mode"] == "on" and seen[0]["version"] == 2
    with factory() as db:
        state = suppression_state(db, sync.user_id, now)
    assert state.quiet is True and state.suppressed is True
    assert (state.quiet_source, state.quiet_since, state.quiet_until) == ("user", now, None)
    assert state.plan_mode == "on"

    # A client cannot write either: the body refuses the keys and nothing changes.
    for body in ({"quiet": {"on": False}}, {"plan_mode": "off"}, {"quiet_user_on": False}):
        refused = sync.a.patch("/v1/me/profile", json=body, headers=sync.headers_a)
        assert refused.status_code == 422, refused.text
    assert sync.get("b") == seen[0]


def test_a_quiet_with_an_end_reads_as_off_from_that_moment_on_both_instances(
    make_app: AppFactory,
) -> None:
    """The applications' clock is the provider's; the test sets it, nothing waits."""
    from oddvex_api.providers import SyntheticProvider

    clock = {"now": FROZEN_NOW}
    provider = SyntheticProvider(seed=20260101, clock=lambda: clock["now"])
    first, second = make_app(provider=provider), make_app(provider=provider)
    with TestClient(first) as a, TestClient(second) as b:
        from .conftest import register

        account = register(a, EMAIL)
        enable_profile(first)
        headers_a = {"Authorization": f"Bearer {account['access_token']}"}
        headers_b = login(b)
        end = FROZEN_NOW + timedelta(hours=1)
        with first.state.session_factory() as db:
            service.set_quiet(
                db, account["user"]["id"], on=True, source="plan", now=FROZEN_NOW, until=end
            )
            db.commit()
        for moment, on in (
            (FROZEN_NOW, True),
            (end - timedelta(seconds=1), True),
            (end, False),
            (end + timedelta(days=1), False),
        ):
            clock["now"] = moment
            for client, headers in ((a, headers_a), (b, headers_b)):
                quiet = client.get("/v1/me/profile", headers=headers).json()["quiet"]
                assert quiet["on"] is on, moment
                if on:
                    assert quiet == {
                        "on": True,
                        "source": "plan",
                        "since": "2026-03-14T19:30:00Z",
                        "until": "2026-03-14T20:30:00Z",
                    }
                else:
                    assert quiet == {"on": False, "source": None, "since": None, "until": None}
            with second.state.session_factory() as db:
                assert suppression_state(db, account["user"]["id"], moment).quiet is on
