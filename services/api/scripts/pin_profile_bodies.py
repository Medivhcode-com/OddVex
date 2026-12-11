"""Record what ``PATCH /v1/me/profile`` answered before F06 (Dollar View) to bodies that
carry a ``dollar_view`` key.

F06 must leave that route exactly as it was while the ``dollar_view`` flag is off, errors
included. This script writes ``tests/dollar_view_data/profile_bodies.json`` from the code
on ``PYTHONPATH``; it was run with the ``src`` of commit ``20f03ac`` (the commit before
F06) first on the path::

    git archive 20f03ac services/api | tar -x -C /tmp/base
    PYTHONPATH=/tmp/base/services/api/src .venv/bin/python scripts/pin_profile_bodies.py

It refuses to run on code that already knows the setting, so the record cannot be written
from the code it checks. ``tests/test_dollar_view_profile.py`` compares the answers with the
flag off against it, byte for byte.
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "dollar_view_data" / "profile_bodies.json"

#: Each body is sent as JSON to ``PATCH /v1/me/profile`` by a signed-in account.
BODIES: list[object] = [
    {"dollar_view": True},
    {"dollar_view": False},
    {"dollar_view": "yes"},
    {"dollar_view": None},
    {"dollar_view": 1},
    {"state": "ZZ", "dollar_view": True},
    {"state": "ZZ", "dollar_view": "yes"},
    {"state": "ZZ", "dollar_view": None},
    {"state": "NJ", "dollar_view": True},
    {"unit_size": None, "dollar_view": False},
    {"dollar_view": True, "plan_mode": "on"},
    {},
    [{"dollar_view": True}],
    "dollar_view",
]


def main() -> None:
    from fastapi.testclient import TestClient

    import oddvex_api
    from oddvex_api.config import Settings
    from oddvex_api.flags.service import set_flag
    from oddvex_api.main import create_app
    from oddvex_api.providers import SyntheticProvider

    if (Path(oddvex_api.__file__).parent / "profile" / "update.py").exists():
        sys.exit("refusing: this code already has the Dollar View setting")
    frozen = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None,
            env="test",
            database_url=f"sqlite:///{folder}/pin.db",
            rate_limit_enabled=False,
            log_level="WARNING",
        )
        app = create_app(settings, provider=SyntheticProvider(seed=20260101, clock=lambda: frozen))
        with TestClient(app) as client:
            account = client.post(
                "/v1/auth/register",
                json={
                    "email": "pin@example.test",
                    "password": "correct-horse-battery",
                    "display_name": "Pin",
                    "age_confirmed": True,
                },
            ).json()
            with app.state.session_factory() as db:
                set_flag(db, "profile_settings", True)
                db.commit()
            headers = {"Authorization": f"Bearer {account['access_token']}"}
            record = []
            for body in BODIES:
                response = client.patch("/v1/me/profile", json=body, headers=headers)
                record.append(
                    {"body": body, "status": response.status_code, "answer": response.text}
                )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(record, indent=1) + "\n")
    print(f"wrote {OUT} ({len(record)} bodies)")


if __name__ == "__main__":
    main()
