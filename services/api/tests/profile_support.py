"""Shared set-up for the profile settings tests (P0.4).

Everything is synthetic: accounts are registered through the API with ``@example.test``
addresses and the sportsbooks are the fictional ones of the synthetic provider.

``Sync`` is the arrangement the "Done when" line is tested with: one account signed in
twice, session A on one application instance and session B on a second instance. The two
instances are built separately and share nothing but the database, so a change that was
not committed, or that lived in the memory of one process, is not seen by the other.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.flags import service as flags

from .conftest import PASSWORD, AppFactory, register

FLAG = "profile_settings"
EMAIL = "ada@example.test"
Headers = dict[str, str]


def enable_profile(app: FastAPI, enabled: bool = True) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, FLAG, enabled)
        db.commit()


def login(client: TestClient, email: str = EMAIL) -> Headers:
    """A further session of an account that exists: a second token from the login route."""
    response = client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@dataclass
class Sync:
    """Two sessions of one user, each talking to its own application instance."""

    a: TestClient
    b: TestClient
    headers_a: Headers
    headers_b: Headers
    user_id: str

    def get(self, side: str) -> dict[str, Any]:
        client, headers = (self.a, self.headers_a) if side == "a" else (self.b, self.headers_b)
        response = client.get("/v1/me/profile", headers=headers)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def patch(self, side: str, body: dict[str, Any]) -> dict[str, Any]:
        client, headers = (self.a, self.headers_a) if side == "a" else (self.b, self.headers_b)
        response = client.patch("/v1/me/profile", json=body, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]


@pytest.fixture
def sync(make_app: AppFactory) -> Iterator[Sync]:
    first, second = make_app(), make_app()
    assert first is not second and first.state.engine is not second.state.engine
    with TestClient(first) as a, TestClient(second) as b:
        account = register(a, EMAIL)
        enable_profile(first)
        # F08: Clear Mode on too, so the display mode has a second value to sync.
        with first.state.session_factory() as db:
            flags.set_flag(db, "clear_mode", True)
            db.commit()
        yield Sync(
            a=a,
            b=b,
            headers_a={"Authorization": f"Bearer {account['access_token']}"},
            headers_b=login(b),
            user_id=account["user"]["id"],
        )
