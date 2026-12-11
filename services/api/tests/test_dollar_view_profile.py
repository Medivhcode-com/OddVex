"""F06: the Dollar View setting in the profile, with the flag off and on.

While the ``dollar_view`` flag is off the profile routes answer exactly as before F06: the
document has no ``dollar_view`` key, and every body that carries one gets the answer
recorded from the code before F06 (``tests/dollar_view_data/profile_bodies.json``, written
by ``scripts/pin_profile_bodies.py`` from commit ``20f03ac``), byte for byte.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import AuditLog, ProfileSettings

from .conftest import AppFactory, register
from .profile_support import EMAIL, enable_profile
from .test_dollar_view_done_when import enable_dollar_view

RECORDED = Path(__file__).parent / "dollar_view_data" / "profile_bodies.json"
Headers = dict[str, str]


@pytest.fixture
def profile_app(make_app: AppFactory) -> Iterator[tuple[FastAPI, TestClient, Headers]]:
    app = make_app()
    with TestClient(app) as client:
        account = register(client, EMAIL)
        enable_profile(app)
        yield app, client, {"Authorization": f"Bearer {account['access_token']}"}


def test_flag_off_answers_every_recorded_body_as_before_f06(
    profile_app: tuple[FastAPI, TestClient, Headers],
) -> None:
    _, client, headers = profile_app
    recorded = json.loads(RECORDED.read_text())
    assert len(recorded) >= 14
    for entry in recorded:
        response = client.patch("/v1/me/profile", json=entry["body"], headers=headers)
        assert (response.status_code, response.text) == (entry["status"], entry["answer"]), entry[
            "body"
        ]


def test_flag_on_validates_the_setting_strictly(
    profile_app: tuple[FastAPI, TestClient, Headers],
) -> None:
    app, client, headers = profile_app
    enable_dollar_view(app)
    for bad in ("yes", None, 1, 0, "true"):
        response = client.patch("/v1/me/profile", json={"dollar_view": bad}, headers=headers)
        assert response.status_code == 422, bad
        assert response.json()["error"]["details"][0]["loc"] == ["body", "dollar_view"]
    both = client.patch(
        "/v1/me/profile", json={"state": "ZZ", "dollar_view": "yes"}, headers=headers
    ).json()["error"]["details"]
    assert [d["loc"] for d in both] == [["body", "state"], ["body", "dollar_view"]]
    # Still no other unknown key.
    refused = client.patch("/v1/me/profile", json={"plan_mode": "on"}, headers=headers)
    assert refused.json()["error"]["details"][0]["type"] == "extra_forbidden"


def test_writer_counts_audits_and_skips_a_change_that_changes_nothing(
    profile_app: tuple[FastAPI, TestClient, Headers],
) -> None:
    app, client, headers = profile_app
    enable_dollar_view(app)
    start = client.get("/v1/me/profile", headers=headers).json()
    assert start["version"] == 0 and start["dollar_view"] is False
    # Asking for the default writes nothing and creates no row.
    same = client.patch("/v1/me/profile", json={"dollar_view": False}, headers=headers).json()
    assert same == start
    on = client.patch("/v1/me/profile", json={"dollar_view": True}, headers=headers).json()
    assert on["version"] == 1
    again = client.patch("/v1/me/profile", json={"dollar_view": True}, headers=headers).json()
    assert again == on
    with app.state.session_factory() as db:
        audits = list(db.scalars(select(AuditLog).where(AuditLog.action == "profile.update")))
        assert [a.details for a in audits] == [{"fields": ["dollar_view"]}]


def test_flag_off_after_use_hides_the_key_keeps_the_row_and_exports_it(
    profile_app: tuple[FastAPI, TestClient, Headers],
) -> None:
    app, client, headers = profile_app
    enable_dollar_view(app)
    client.patch("/v1/me/profile", json={"dollar_view": True}, headers=headers)
    enable_dollar_view(app, False)
    document = client.get("/v1/me/profile", headers=headers).json()
    assert "dollar_view" not in document
    with app.state.session_factory() as db:
        assert db.scalars(select(ProfileSettings.dollar_view)).one() is True
    exported = _export_profile(client, headers)
    assert exported["dollar_view"] is True
    # Back on: the stored choice is what the profile says.
    enable_dollar_view(app)
    assert client.get("/v1/me/profile", headers=headers).json()["dollar_view"] is True


def test_export_has_no_key_for_an_account_that_never_stored_true(
    profile_app: tuple[FastAPI, TestClient, Headers],
) -> None:
    app, client, headers = profile_app
    client.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers)
    assert "dollar_view" not in _export_profile(client, headers)
    enable_dollar_view(app)
    client.patch("/v1/me/profile", json={"dollar_view": False, "state": "PA"}, headers=headers)
    assert "dollar_view" not in _export_profile(client, headers)


def _export_profile(client: TestClient, headers: Headers) -> dict[str, Any]:
    response = client.get("/v1/me/export", headers=headers)
    assert response.status_code == 200, response.text
    section = json.loads(response.content)["profile_settings"]
    assert isinstance(section, dict)
    return section
