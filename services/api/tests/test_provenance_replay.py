"""P0.2: the odds and prop answers carry complete, reproducible provenance on the replay
provider too (the small fictional dataset of ``replay_support``), not only on the synthetic
one."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.providers import ReplayProvider

from .conftest import AppFactory
from .provenance_support import carriers_of, failing_paths, leaves, set_flag_on
from .replay_support import SHIFT_DAYS, replay_dataset, shifted

PROVENANCE = {"provenance": "true"}
#: The replay provider's id of the dataset's quarterback (``replay_support.QB``).
QB = "plr_nfl_pqb"


@pytest.fixture
def replay(make_app: AppFactory) -> Iterator[TestClient]:
    provider = ReplayProvider(replay_dataset(), shift_days=SHIFT_DAYS, clock=lambda: shifted(4, -2))
    with TestClient(make_app(provider=provider)) as client:
        set_flag_on(client)
        yield client


def test_replay_answers_reproduce_from_their_provenance(replay: TestClient) -> None:
    doc = replay.app.openapi()  # type: ignore[attr-defined]
    requests: list[tuple[str, str, dict[str, Any]]] = [("list_events", "/v1/events", {})]
    for event in replay.get("/v1/events").json():
        for market in ("moneyline", "spread", "total"):
            requests.append(
                ("get_event_odds", f"/v1/events/{event['id']}/odds", {"market": market})
            )
    requests += [
        ("list_props", "/v1/props", {}),
        ("get_player_props", f"/v1/players/{QB}/props", {}),
        ("get_player", f"/v1/players/{QB}", {}),
    ]
    problems: list[str] = []
    checked = 0
    for operation, path, params in requests:
        response = replay.get(path, params={**params, **PROVENANCE})
        if response.status_code == 422:  # a market the game does not have
            continue
        assert response.status_code == 200, (path, response.text)
        for carrier in carriers_of(doc, operation, operation, response.json()):
            checked += len(leaves(doc, carrier))
            failed = failing_paths(doc, carrier)
            if failed:
                problems.append(f"{path} {carrier.where}: {sorted(failed)}")
    assert problems == []
    assert checked > 100
