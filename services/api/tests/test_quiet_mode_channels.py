"""F11 "Done when", channels: with Quiet Mode on, no notification is sent on any channel.

P0.6's own channel scenario runs here with the break started and ended through F11's
route (``PUT /v1/me/quiet`` with the user's own token) instead of through server code.
Every sender runs through its real entry point (the worker's alert script, the evaluate
route, reading notifications, a bet, auto-settlement, an import, another member's comment
and follow, the grading script); nothing arrives in the app or by email, and once the
route ends the break the next notification arrives.

P0.6's test module is imported as a module, and only its fixtures by name, so that pytest
does not collect P0.6's scenario a second time here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import ProfileSettings

from . import test_suppression_channels as channels
from .community_support import user_id
from .fakes import ControlledProvider
from .suppression_support import set_flag

# P0.6's fixtures, under their own names (``client`` asks for ``app``, ``app`` for ``world``).
world = channels.world
app = channels.app
client = channels.client

Headers = dict[str, str]


def test_with_quiet_mode_on_no_notification_is_sent_on_any_channel(
    app: FastAPI, client: TestClient, world: ControlledProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(app, "quiet_mode", True)
    headers_of: dict[str, Headers] = {}
    calls = {"start": 0, "end": 0}
    original_member = channels.member

    def recording_member(test_client: TestClient, handle: str, **extra: Any) -> Headers:
        headers = original_member(test_client, handle, **extra)
        headers_of[user_id(test_client, headers)] = headers
        return headers

    def start(app: FastAPI, uid: str, mode: str, now: datetime) -> None:
        assert mode == "quiet_user"
        response = client.put("/v1/me/quiet", json={"on": True}, headers=headers_of[uid])
        assert response.status_code == 200, response.text
        assert response.json()["own_break"] is True and response.json()["on"] is True
        with app.state.session_factory() as db:
            on = {
                row.user_id: (bool(row.quiet_user_on), bool(row.quiet_plan_on))
                for row in db.scalars(select(ProfileSettings))
            }
        assert on == {uid: (True, False)}, on
        calls["start"] += 1

    def end(app: FastAPI, uid: str, now: datetime) -> None:
        response = client.put("/v1/me/quiet", json={"on": False}, headers=headers_of[uid])
        assert response.status_code == 200, response.text
        assert response.json()["on"] is False and response.json()["own_break"] is False
        calls["end"] += 1

    monkeypatch.setattr(channels, "member", recording_member)
    monkeypatch.setattr(channels, "make_quiet", start)
    monkeypatch.setattr(channels, "end_quiet", end)
    channels.test_suppressed_user_receives_nothing_on_any_channel("quiet_user", app, client, world)
    # The break was started and ended through the route, once each.
    assert calls == {"start": 1, "end": 1}
