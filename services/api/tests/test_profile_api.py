"""P0.4 profile routes: the flag, the unknown state, validation, ownership, writes,
bounds, export and delete. Synthetic accounts and sportsbooks only."""

from __future__ import annotations

from typing import Any, get_args

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from oddvex_api.account.schemas import AccountExportOut
from oddvex_api.archive.placement import MAX_BOOKS
from oddvex_api.db import AuditLog, ProfileSettings
from oddvex_api.profile import service
from oddvex_api.profile.catalog import (
    DISPLAY_MODES,
    FLAG,
    MAX_BOOK_KEY_LENGTH,
    MAX_BOOKS_HELD,
    MAX_UNIT_SIZE,
    ODDS_FORMATS,
    UNKNOWN_STATE,
    US_STATES,
    StateCode,
)
from oddvex_api.profile.reader import user_state
from oddvex_api.profile.schemas import ProfileSettingsExportOut
from oddvex_api.profile.update import ProfileSettingsUpdate  # the published body (F06)

from .conftest import (
    FROZEN_NOW,
    AppFactory,
    admin_headers,
    auth_headers,
    set_flag,
)
from .profile_support import enable_profile

Headers = dict[str, str]

DEFAULT_DOCUMENT = {
    "version": 0,
    "updated_at": None,
    "state": "unknown",
    "books_held": [],
    "odds_format": None,
    "unit_size": None,
    "display_mode": "standard",
    "quiet": {"on": False, "source": None, "since": None, "until": None},
    "plan_mode": "off",
}
ROUTES = (
    ("GET", "/v1/me/profile"),
    ("PATCH", "/v1/me/profile"),
    ("GET", "/v1/me/profile/options"),
)


def _clear_never_asked() -> Any:
    """F08's Clear Mode answer, which a body that does not send ``clear`` never asks."""
    raise AssertionError("the Clear Mode answer was read for a body without clear")


@pytest.fixture
def on(app: FastAPI, client: TestClient) -> TestClient:
    """The client of an application whose ``profile_settings`` flag is on."""
    enable_profile(app)
    return client


def rows(app: FastAPI) -> int:
    with app.state.session_factory() as db:
        return db.scalar(select(func.count()).select_from(ProfileSettings)) or 0


def audits(app: FastAPI) -> list[AuditLog]:
    with app.state.session_factory() as db:
        return list(
            db.scalars(
                select(AuditLog)
                .where(AuditLog.action == "profile.update")
                .order_by(AuditLog.created_at, AuditLog.id)
            )
        )


# ------------------------------------------------------------------- the flag
def test_the_flag_is_in_the_catalog_and_off_by_default(client: TestClient) -> None:
    assert client.get("/v1/flags").json()["flags"][FLAG] is False


def test_profile_routes_are_gone_while_the_flag_is_off(
    app: FastAPI, client: TestClient, headers: Headers
) -> None:
    for method, path in ROUTES:
        for sent in ({}, headers):
            response = client.request(method, path, json={"state": "NJ"}, headers=sent)
            assert response.status_code == 404, (method, path)
            assert response.json()["error"] == {
                "code": "feature_disabled",
                "message": "This feature is not available",
                "details": {"flag": FLAG},
            }
    assert rows(app) == 0


def test_switching_the_flag_off_again_closes_the_routes_and_keeps_the_row(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    assert on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers).status_code == 200
    enable_profile(app, False)
    assert on.get("/v1/me/profile", headers=headers).status_code == 404
    assert rows(app) == 1
    enable_profile(app)
    assert on.get("/v1/me/profile", headers=headers).json()["state"] == "NJ"


def test_every_profile_route_requires_a_token(on: TestClient) -> None:
    schema = on.get("/openapi.json").json()
    found = {
        (method.upper(), path)
        for path, item in schema["paths"].items()
        if path.startswith("/v1/me/profile")
        for method in item
    }
    assert found == set(ROUTES)
    for method, path in ROUTES:
        response = on.request(method, path, json={"state": "NJ"})
        assert response.status_code == 401, (method, path)
        assert response.json()["error"]["code"] == "not_authenticated"
        forged = on.request(
            method, path, json={"state": "NJ"}, headers={"Authorization": "Bearer x.y.z"}
        )
        assert forged.status_code == 401, (method, path)


def test_a_suspended_account_is_refused_on_every_profile_route(make_app: AppFactory) -> None:
    app = make_app(admin_emails="boss@example.test")
    with TestClient(app) as client:
        admin = admin_headers(client, "boss@example.test")
        set_flag(client, admin, FLAG, True)
        account = auth_headers(client, "held@example.test")
        user_id = client.get("/v1/me", headers=account).json()["id"]
        suspended = client.post(
            f"/v1/admin/users/{user_id}/suspend", json={"reason": "review"}, headers=admin
        )
        assert suspended.status_code == 200, suspended.text
        for method, path in ROUTES:
            response = client.request(method, path, json={"state": "NJ"}, headers=account)
            assert response.status_code == 401, (method, path)
            assert response.json()["error"]["code"] == "account_suspended", (method, path)
    assert rows(app) == 0


def test_profile_settings_are_free_on_every_plan(make_app: AppFactory) -> None:
    """A foundation with no tier: no entitlement gates it, also once plans are enforced."""
    app = make_app(admin_emails="boss@example.test")
    with TestClient(app) as client:
        admin = admin_headers(client, "boss@example.test")
        set_flag(client, admin, FLAG, True)
        set_flag(client, admin, "premium_gating", True)
        free = auth_headers(client, "free@example.test")
        assert client.get("/v1/me", headers=free).json()["plan"] == "free"
        assert client.get("/v1/me/profile", headers=free).status_code == 200
        changed = client.patch("/v1/me/profile", json={"state": "NV"}, headers=free)
        assert changed.status_code == 200 and changed.json()["state"] == "NV"
        assert client.get("/v1/me/profile/options", headers=free).status_code == 200


# ------------------------------------------------------------ unknown state
def test_a_new_account_has_the_unknown_state_and_no_state_is_assumed(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    assert on.get("/v1/me/profile", headers=headers).json() == DEFAULT_DOCUMENT
    assert rows(app) == 0, "a read writes nothing"
    user_id = on.get("/v1/me", headers=headers).json()["id"]
    with app.state.session_factory() as db:
        assert user_state(db, user_id) is None
    # The first write of another field stores the unknown state as a value of its own.
    assert on.patch("/v1/me/profile", json={"unit_size": 10}, headers=headers).status_code == 200
    with app.state.session_factory() as db:
        assert db.scalar(select(ProfileSettings.state)) == UNKNOWN_STATE == "unknown"
        assert user_state(db, user_id) is None
    assert on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers).status_code == 200
    with app.state.session_factory() as db:
        assert user_state(db, user_id) == "NJ"
    # And it can be set back to unknown: everything that depends on it hides again.
    back = on.patch("/v1/me/profile", json={"state": "unknown"}, headers=headers)
    assert back.json()["state"] == "unknown"
    with app.state.session_factory() as db:
        assert user_state(db, user_id) is None


def test_state_accepts_only_unknown_and_the_51_codes(on: TestClient, headers: Headers) -> None:
    assert len(US_STATES) == 51 and "DC" in US_STATES and UNKNOWN_STATE not in US_STATES
    assert set(get_args(StateCode)) == {UNKNOWN_STATE, *US_STATES}
    assert list(US_STATES.values()) == sorted(US_STATES.values()), "listed by name"
    for code in (UNKNOWN_STATE, *US_STATES):
        response = on.patch("/v1/me/profile", json={"state": code}, headers=headers)
        assert response.status_code == 200 and response.json()["state"] == code, code
    last = on.get("/v1/me/profile", headers=headers).json()
    for bad in ("nj", "PR", "XX", "", "New Jersey", "US", "UNKNOWN", 7, True, ["NJ"]):
        response = on.patch("/v1/me/profile", json={"state": bad}, headers=headers)
        assert response.status_code == 422, bad
    assert on.get("/v1/me/profile", headers=headers).json() == last


# ----------------------------------------------------------------- validation
def test_null_is_accepted_for_unit_size_only(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    """Walks the request model, so a field added later is checked too."""
    on.patch(
        "/v1/me/profile",
        json={"state": "NJ", "books_held": ["summit"], "odds_format": "decimal", "unit_size": 5},
        headers=headers,
    )
    before = on.get("/v1/me/profile", headers=headers).json()
    for name in ProfileSettingsUpdate.model_fields:
        response = on.patch("/v1/me/profile", json={name: None}, headers=headers)
        if name == "unit_size":
            assert response.status_code == 200 and response.json()["unit_size"] is None
            continue
        assert response.status_code == 422, name
        assert response.json()["error"]["code"] == "validation_error", name
    after = on.get("/v1/me/profile", headers=headers).json()
    assert after == {**before, "unit_size": None, "version": before["version"] + 1}
    # The schema does not suggest that leaving a field out sets a default.
    properties = app.openapi()["components"]["schemas"]["ProfileSettingsUpdate"]["properties"]
    assert set(properties) == set(ProfileSettingsUpdate.model_fields)
    assert not [name for name, schema in properties.items() if "default" in schema]


def test_a_body_must_carry_a_known_field_and_nothing_else(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    for body in (
        {},
        {"role": "admin"},
        {"plan": "premium"},
        {"user_id": "x"},
        {"version": 99},
        {"state": "NJ", "version": 99},
        {"state": "NJ", "role": "admin"},
        {"quiet": {"on": True}},
        {"plan_mode": "on"},
        {"updated_at": "2026-01-01T00:00:00Z"},
        {"odds_format": "fractional"},
        {"display_mode": "clear"},
    ):
        response = on.patch("/v1/me/profile", json=body, headers=headers)
        assert response.status_code == 422, body
    assert on.get("/v1/me/profile", headers=headers).json() == DEFAULT_DOCUMENT
    assert rows(app) == 0 and audits(app) == []
    assert on.get("/v1/me", headers=headers).json()["role"] == "user"


def test_books_held_bounds_and_order(app: FastAPI, on: TestClient, headers: Headers) -> None:
    assert MAX_BOOKS_HELD == MAX_BOOKS == 20
    keys = [b["key"] for b in on.get("/v1/me/profile/options", headers=headers).json()["books"]]
    assert keys == ["northline", "cardinal", "summit", "blueharbor", "kestrel", "oldmill"]
    # Stored and answered in the provider's order, without repeats, whatever was sent.
    answer = on.patch(
        "/v1/me/profile",
        json={"books_held": ["summit", "northline", "summit"]},
        headers=headers,
    )
    assert answer.json()["books_held"] == ["northline", "summit"]
    # The same set in another order is not a change.
    again = on.patch(
        "/v1/me/profile", json={"books_held": ["northline", "summit"]}, headers=headers
    )
    assert again.json()["version"] == answer.json()["version"] == 1

    unknown = on.patch(
        "/v1/me/profile", json={"books_held": ["summit", "nosuchbook"]}, headers=headers
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"] == {
        "code": "unknown_sportsbook",
        "message": "Unknown sportsbook key",
        "details": {"unknown": ["nosuchbook"]},
    }
    # The limit is on the list as sent, before repeats are removed: 21 is always 422.
    assert on.patch("/v1/me/profile", json={"books_held": ["summit"] * 20}, headers=headers).json()[
        "books_held"
    ] == ["summit"]
    for body in (
        {"books_held": ["summit"] * 21},
        {"books_held": [""]},
        {"books_held": ["x" * (MAX_BOOK_KEY_LENGTH + 1)]},
        {"books_held": "summit"},
        {"books_held": [7]},
    ):
        response = on.patch("/v1/me/profile", json=body, headers=headers)
        assert response.status_code == 422, body
        assert response.json()["error"]["code"] == "validation_error", body
    assert on.get("/v1/me/profile", headers=headers).json()["books_held"] == ["summit"]
    # The echo of unknown keys is bounded by 20 keys of 64 characters.
    worst = on.patch(
        "/v1/me/profile",
        json={"books_held": [f"{i:02d}" + "x" * (MAX_BOOK_KEY_LENGTH - 2) for i in range(20)]},
        headers=headers,
    )
    assert worst.status_code == 422 and len(worst.json()["error"]["details"]["unknown"]) == 20
    assert len(worst.content) < 20 * (MAX_BOOK_KEY_LENGTH + 4) + 200


def test_a_patch_replaces_the_whole_stored_list_including_keys_the_provider_dropped(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    """The data provider can change (synthetic, replay, a licensed feed). A stored key it
    no longer has is not returned, is not merged back in, and goes at the next write."""
    on.patch("/v1/me/profile", json={"books_held": ["northline"]}, headers=headers)
    with app.state.session_factory() as db:
        row = db.scalars(select(ProfileSettings)).one()
        # What an earlier provider's key looks like in the table.
        db.execute(
            ProfileSettings.__table__.update()
            .where(ProfileSettings.user_id == row.user_id)
            .values(books_held=["northline", "gonebook"])
        )
        db.commit()
    assert on.get("/v1/me/profile", headers=headers).json()["books_held"] == ["northline"]
    answer = on.patch("/v1/me/profile", json={"books_held": ["northline"]}, headers=headers)
    # Compared with the stored list, so this is a change although nothing shows.
    assert answer.json()["books_held"] == ["northline"] and answer.json()["version"] == 2
    with app.state.session_factory() as db:
        assert db.scalar(select(ProfileSettings.books_held)) == ["northline"]


def test_unit_size_bounds_and_rounding(on: TestClient, headers: Headers) -> None:
    assert MAX_UNIT_SIZE == 1_000_000
    for value, stored in ((25, 25.0), (0.01, 0.01), (10.005, 10.01), (1_000_000, 1_000_000.0)):
        response = on.patch("/v1/me/profile", json={"unit_size": value}, headers=headers)
        assert response.status_code == 200 and response.json()["unit_size"] == stored, value
    before = on.get("/v1/me/profile", headers=headers).json()
    for bad in (0, -1, -0.01, 1_000_000.01, 1e12, "ten", "25", True, [5]):
        response = on.patch("/v1/me/profile", json={"unit_size": bad}, headers=headers)
        assert response.status_code == 422, bad
    rounds_to_zero = on.patch("/v1/me/profile", json={"unit_size": 0.004}, headers=headers)
    assert rounds_to_zero.status_code == 422
    assert rounds_to_zero.json()["error"]["code"] == "invalid_unit_size"
    assert on.get("/v1/me/profile", headers=headers).json() == before


def test_odds_format_takes_the_three_formats(on: TestClient, headers: Headers) -> None:
    assert ODDS_FORMATS == ("american", "decimal", "implied_probability")
    assert DISPLAY_MODES == ("standard", "clear")  # clear is F08's (tests/test_clear_mode.py)
    for name in (*reversed(ODDS_FORMATS),):
        response = on.patch("/v1/me/profile", json={"odds_format": name}, headers=headers)
        assert response.status_code == 200 and response.json()["odds_format"] == name


def test_options_list_what_the_form_offers(on: TestClient, headers: Headers) -> None:
    options = on.get("/v1/me/profile/options", headers=headers).json()
    assert options["states"][:2] == [
        {"code": "AL", "name": "Alabama"},
        {"code": "AK", "name": "Alaska"},
    ]
    assert len(options["states"]) == 51
    assert {"code": "DC", "name": "District of Columbia"} in options["states"]
    assert options["unknown_state"] == "unknown"
    assert options["books"][0] == {"key": "northline", "name": "Northline"}
    assert options["odds_formats"] == ["american", "decimal", "implied_probability"]
    assert options["display_modes"] == ["standard"]
    assert options["max_books_held"] == 20 and options["max_unit_size"] == 1_000_000
    assert options["data_mode"] == "synthetic"


# ------------------------------------------------------------------ ownership
def test_one_user_never_reads_or_changes_another_users_profile(
    on: TestClient, headers: Headers, other_headers: Headers
) -> None:
    mine = on.patch(
        "/v1/me/profile",
        json={"state": "NJ", "books_held": ["summit"], "unit_size": 40},
        headers=headers,
    ).json()
    assert on.get("/v1/me/profile", headers=other_headers).json() == DEFAULT_DOCUMENT
    theirs = on.patch("/v1/me/profile", json={"state": "PA"}, headers=other_headers).json()
    assert theirs["version"] == 1 and theirs["books_held"] == [] and theirs["unit_size"] is None
    assert on.get("/v1/me/profile", headers=headers).json() == mine


# --------------------------------------------------------------------- writes
def test_a_write_that_changes_nothing_writes_nothing(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    # Values equal to the defaults: no row is created. (There is no default odds format
    # to repeat: sending one is a choice, see the test below.)
    same = on.patch(
        "/v1/me/profile",
        json={"state": "unknown", "books_held": [], "unit_size": None},
        headers=headers,
    )
    assert same.status_code == 200 and same.json() == DEFAULT_DOCUMENT
    assert rows(app) == 0 and audits(app) == []
    first = on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers).json()
    assert first["version"] == 1 and first["updated_at"] == "2026-03-14T19:30:00Z"
    repeat = on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers).json()
    assert repeat == first
    assert len(audits(app)) == 1
    # One field of two changes: the version moves once and the audit names that field.
    mixed = on.patch(
        "/v1/me/profile", json={"state": "NJ", "odds_format": "decimal"}, headers=headers
    ).json()
    assert mixed["version"] == 2
    assert sorted(row.details["fields"] for row in audits(app)) == [["odds_format"], ["state"]]


def test_the_odds_format_is_null_until_chosen_and_no_other_write_sets_it(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    """A client shows its device's format while the account holds no choice. So the row
    that a state, a book, a unit size, a quiet (F11, F23) or Plan Mode creates must not
    record a format: if it read as `american`, every client would replace a device's
    Decimal with American the moment anything else was saved."""
    user_id = on.get("/v1/me", headers=headers).json()["id"]
    with app.state.session_factory() as db:
        service.set_quiet(db, user_id, on=True, source="plan", now=FROZEN_NOW)
        db.commit()
    seen = on.get("/v1/me/profile", headers=headers).json()
    assert (seen["version"], seen["odds_format"]) == (1, None)
    with app.state.session_factory() as db:
        service.set_plan_mode(db, user_id, mode="on", now=FROZEN_NOW)
        service.set_quiet(db, user_id, on=True, source="user", now=FROZEN_NOW)
        db.commit()
        row = db.get(ProfileSettings, user_id)
        assert row is not None and row.odds_format is None
    for body in ({"state": "PA"}, {"books_held": ["summit"]}, {"unit_size": 10}):
        answer = on.patch("/v1/me/profile", json=body, headers=headers).json()
        assert answer["odds_format"] is None, body
    assert answer["version"] == 6
    exported = on.get("/v1/me/export", headers=headers).json()["profile_settings"]
    assert exported["odds_format"] is None
    # Only an explicit choice sets it, American included, and it is then kept.
    chosen = on.patch("/v1/me/profile", json={"odds_format": "american"}, headers=headers).json()
    assert (chosen["version"], chosen["odds_format"]) == (7, "american")
    assert audits(app)[-1].details == {"fields": ["odds_format"]}
    on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers)
    with app.state.session_factory() as db:
        service.set_quiet(db, user_id, on=False, source="plan", now=FROZEN_NOW)
        db.commit()
    assert on.get("/v1/me/profile", headers=headers).json()["odds_format"] == "american"
    # It cannot be un-chosen: null is refused like any other value it does not take.
    refused = on.patch("/v1/me/profile", json={"odds_format": None}, headers=headers)
    assert refused.status_code == 422


def test_the_audit_row_names_the_fields_and_never_their_values(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    on.patch(
        "/v1/me/profile",
        json={
            "state": "NJ",
            "books_held": ["kestrel"],
            "unit_size": 77.25,
            "odds_format": "decimal",
        },
        headers=headers,
    )
    (row,) = audits(app)
    assert row.details == {"fields": ["books_held", "odds_format", "state", "unit_size"]}
    assert row.entity_type == "profile_settings" and row.entity_id == row.user_id
    text = repr(row.details)
    assert "NJ" not in text and "kestrel" not in text and "77" not in text


def test_the_version_is_incremented_in_the_database_not_from_a_value_read_earlier(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    """A session that loaded the row before another write must not store a stale
    version: the writer reads the stored row again and the increment is done in SQL."""
    user_id = on.get("/v1/me", headers=headers).json()["id"]
    on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers)
    with app.state.session_factory() as stale:
        loaded = stale.get(ProfileSettings, user_id)
        assert loaded is not None and loaded.version == 1 and loaded.state == "NJ"
        # Another session writes twice while this one holds its copy.
        on.patch("/v1/me/profile", json={"state": "CO"}, headers=headers)
        on.patch("/v1/me/profile", json={"odds_format": "decimal"}, headers=headers)
        assert loaded.version == 1, "the copy in this session is stale"
        row, changed = service.update_profile(
            stale,
            app.state.provider,
            user_id,
            ProfileSettingsUpdate(state="NJ", unit_size=5),
            FROZEN_NOW,
            clear_answer=_clear_never_asked,
        )
        stale.commit()
        assert row is not None and row.version == 4
        # NJ is a change again (the stored value was CO), compared with the database.
        assert changed == ["state", "unit_size"]
    document = on.get("/v1/me/profile", headers=headers).json()
    assert (document["version"], document["state"], document["odds_format"]) == (4, "NJ", "decimal")


def test_a_first_write_that_meets_an_existing_row_updates_it(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    """Where there is no row lock (SQLite) two first writes can both find no row. The
    insert of the defaults then does nothing and the update still applies."""
    user_id = on.get("/v1/me", headers=headers).json()["id"]
    with app.state.session_factory() as db:
        service._insert_defaults(db, user_id, FROZEN_NOW)
        service._insert_defaults(db, user_id, FROZEN_NOW)  # the second one collides
        db.commit()
    assert rows(app) == 1
    assert on.get("/v1/me/profile", headers=headers).json() == {
        **DEFAULT_DOCUMENT,
        "updated_at": "2026-03-14T19:30:00Z",
    }
    assert on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers).json()["version"] == 1


def test_a_write_for_an_account_that_is_gone_is_refused_cleanly(
    app: FastAPI, on: TestClient, headers: Headers
) -> None:
    with app.state.session_factory() as db:
        with pytest.raises(service.ProfileOwnerMissing):
            service.update_profile(
                db,
                app.state.provider,
                "0" * 32,
                ProfileSettingsUpdate(state="NJ"),
                FROZEN_NOW,
                clear_answer=_clear_never_asked,
            )
        with pytest.raises(service.ProfileOwnerMissing):
            service._insert_defaults(db, "0" * 32, FROZEN_NOW)
        db.rollback()
    assert rows(app) == 0


# ---------------------------------------------------------- export and delete
def test_every_stored_column_is_in_the_export() -> None:
    columns = {column.name for column in ProfileSettings.__table__.columns}
    assert columns - {"user_id"} == set(ProfileSettingsExportOut.model_fields)
    assert "profile_settings" in AccountExportOut.model_fields
    # Appended after every member before it; F01 appended entitlement_uses right after it
    # (later items append after that: F02 its two inbox fields, F05 records_statements,
    # F15 bet_tags and bet_tag_links).
    fields = list(AccountExportOut.model_fields)
    assert fields.index("profile_settings") == fields.index("entitlement_grants") + 1
    assert fields.index("entitlement_uses") == fields.index("profile_settings") + 1
    assert fields[fields.index("profile_settings") + 1 :] == [
        "entitlement_uses",
        "sync_inbox_resolutions",
        "sync_source_records",
        "records_statements",
        "bet_tags",
        "bet_tag_links",
    ]


def test_export_and_delete_cover_profile_settings(
    app: FastAPI, on: TestClient, headers: Headers, other_headers: Headers
) -> None:
    assert on.get("/v1/me/export", headers=headers).json()["profile_settings"] is None
    user_id = on.get("/v1/me", headers=headers).json()["id"]
    on.patch(
        "/v1/me/profile",
        json={"state": "NJ", "books_held": ["summit"], "unit_size": 12.5, "odds_format": "decimal"},
        headers=headers,
    )
    on.patch("/v1/me/profile", json={"state": "PA"}, headers=other_headers)
    with app.state.session_factory() as db:
        service.set_quiet(db, user_id, on=True, source="user", now=FROZEN_NOW)
        db.commit()
    expected: dict[str, Any] = {
        "state": "NJ",
        "books_held": ["summit"],
        "odds_format": "decimal",
        "unit_size": 12.5,
        "display_mode": "standard",
        "quiet_user_on": True,
        "quiet_user_since": "2026-03-14T19:30:00Z",
        "quiet_user_until": None,
        "quiet_plan_on": False,
        "quiet_plan_since": None,
        "quiet_plan_until": None,
        "plan_mode": "off",
        "version": 2,
        "created_at": "2026-03-14T19:30:00Z",
        "updated_at": "2026-03-14T19:30:00Z",
    }
    exported = on.get("/v1/me/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["profile_settings"] == expected
    AccountExportOut.model_validate(exported.json())
    # The export is the stored row, flag on or off.
    enable_profile(app, False)
    assert on.get("/v1/me/export", headers=headers).json()["profile_settings"] == expected

    assert rows(app) == 2
    assert on.delete("/v1/me", headers=headers).status_code == 204
    with app.state.session_factory() as db:
        assert list(db.scalars(select(ProfileSettings.state))) == ["PA"]
