"""Shared set-up for the suppression hook tests (P0.6).

Everything is synthetic: accounts are registered through the API with ``@example.test``
addresses, the world is the seeded synthetic provider under a controlled clock, and a
user is made quiet with P0.4's own writers (``set_quiet``, ``set_plan_mode``), exactly as
F11 and F23 will.

The three modes every scenario runs in:

* ``none``: the user is not quiet; everything reaches them.
* ``quiet_user``: the user's own Quiet Mode is on (what F11 writes).
* ``quiet_plan``: Plan Mode is on and the plan started a quiet (what F23 writes).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI

from oddvex_api.flags import service as flags
from oddvex_api.profile import service as profile
from oddvex_api.suppression.hook import FLAG

MODES = ("none", "quiet_user", "quiet_plan")
SUPPRESSED_MODES = ("quiet_user", "quiet_plan")
#: The header value a suppressed answer carries, per mode.
SOURCE = {"quiet_user": "user", "quiet_plan": "plan"}


def enable_hook(app: FastAPI, enabled: bool = True) -> None:
    """Switch the ``suppression_hook`` flag, as ``PUT /v1/admin/flags`` would."""
    with app.state.session_factory() as db:
        flags.set_flag(db, FLAG, enabled)
        db.commit()


def set_flag(app: FastAPI, key: str, enabled: bool) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, key, enabled)
        db.commit()


def make_quiet(app: FastAPI, user_id: str, mode: str, now: datetime) -> None:
    """Put ``user_id`` in ``mode`` at ``now`` with P0.4's writers, and commit."""
    with app.state.session_factory() as db:
        if mode == "quiet_user":
            profile.set_quiet(db, user_id, on=True, source="user", now=now)
        elif mode == "quiet_plan":
            profile.set_plan_mode(db, user_id, mode="on", now=now)
            profile.set_quiet(db, user_id, on=True, source="plan", now=now)
        else:
            assert mode == "none", mode
        db.commit()


def end_quiet(app: FastAPI, user_id: str, now: datetime) -> None:
    """End every quiet of ``user_id`` (both slots) and switch Plan Mode off."""
    with app.state.session_factory() as db:
        for source in ("user", "plan"):
            profile.set_quiet(db, user_id, on=False, source=source, now=now)  # type: ignore[arg-type]
        profile.set_plan_mode(db, user_id, mode="off", now=now)
        db.commit()
