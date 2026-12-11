"""F11 "Done when", surfaces: with Quiet Mode on, no opportunity surface renders.

P0.6's own surface scenario runs here with the quiet started and ended through F11's
route (``PUT /v1/me/quiet`` with the user's own token) instead of through server code.
Every probe checks that the answer equals the no-market oracle and carries
``X-OddVex-Suppressed: user``, and that the same request with the break ended differs.

P0.6's test module is imported as a module, and only its fixtures by name, so that pytest
does not collect P0.6's scenario a second time here.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi import FastAPI
from sqlalchemy import select

from oddvex_api.db import ProfileSettings

from . import test_suppression_surfaces as surfaces
from .suppression_support import set_flag

# P0.6's fixtures, under their own names (``scene`` asks for ``app`` and ``world``).
world = surfaces.world
app = surfaces.app
scene = surfaces.scene


def _own_slots(app: FastAPI) -> dict[str, tuple[bool, bool]]:
    """Each stored row's (user slot on, plan slot on), by user id."""
    with app.state.session_factory() as db:
        return {
            row.user_id: (bool(row.quiet_user_on), bool(row.quiet_plan_on))
            for row in db.scalars(select(ProfileSettings))
        }


def test_with_quiet_mode_on_no_opportunity_surface_renders(
    scene: surfaces.Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(scene.app, "quiet_mode", True)
    calls = {"start": 0, "end": 0}

    def start(app: FastAPI, user_id: str, mode: str, now: datetime) -> None:
        assert (user_id, mode) == (scene.ada_id, "quiet_user")
        response = scene.client.put("/v1/me/quiet", json={"on": True}, headers=scene.ada)
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["on"], body["source"], body["own_break"], body["plan_break"]) == (
            True,
            "user",
            True,
            False,
        )
        slots = _own_slots(app)
        assert slots.pop(scene.ada_id) == (True, False)
        assert not any(on for pair in slots.values() for on in pair), slots
        calls["start"] += 1

    def end(app: FastAPI, user_id: str, now: datetime) -> None:
        assert user_id == scene.ada_id
        response = scene.client.put("/v1/me/quiet", json={"on": False}, headers=scene.ada)
        assert response.status_code == 200, response.text
        assert response.json()["on"] is False and response.json()["own_break"] is False
        assert _own_slots(app).get(scene.ada_id) == (False, False)
        calls["end"] += 1

    monkeypatch.setattr(surfaces, "make_quiet", start)
    monkeypatch.setattr(surfaces, "end_quiet", end)
    problems = [
        problem
        for probe in surfaces.PROBES
        for problem in surfaces._check(scene, probe, "quiet_user")
    ]
    assert problems == []
    # Every probe started and ended the break through the route: an edit of P0.6's
    # scenario that stopped calling them would fail here.
    assert calls == {"start": len(surfaces.PROBES), "end": len(surfaces.PROBES)}
