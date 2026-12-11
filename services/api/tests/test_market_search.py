"""F13 Plain-English market search, through the API.

The Done-when line ("a fixture list of 100 phrases each resolves or disambiguates with no
wrong silent match") is the first test. Synthetic data only; the provider clock is frozen.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.assistant import safeguards
from oddvex_api.providers import SyntheticProvider
from oddvex_api.suppression.walkers import price_bearing_operations

from .conftest import FROZEN_NOW, AppFactory, admin_headers, auth_headers, set_flag
from .search_support import (
    PATH,
    body,
    choice_id,
    expected_href,
    pairs_are_distinct,
    phrases,
    switch_on,
    target_id,
)
from .suppression_support import make_quiet

PHRASES = phrases()


@pytest.fixture
def search(app: FastAPI, client: TestClient) -> TestClient:
    switch_on(app)
    return client


def _assert_matches(entry: dict[str, Any], result: dict[str, Any]) -> None:
    expect = entry["expect"]
    pins = entry.get("pins", {})
    assert (result["status"], result["reason"]) == (expect["status"], expect["reason"])
    assert result["explanation"] == expect["explanation"]
    if expect["status"] == "resolved":
        target = result["target"]
        assert target is not None and result["choices"] == []
        wanted = expect["target"]
        assert (target["kind"], target_id(target), target["market"]) == (
            wanted["kind"],
            wanted["id"],
            wanted["market"],
        )
        assert target["href"] == expected_href(wanted["kind"], wanted["id"], wanted["market"])
    elif expect["status"] == "choose":
        assert result["target"] is None and result["choices"]
        got = [
            {
                "id": choice_id(c, pins),
                "market": c["target"]["market"] if c["target"] else None,
                "label": c["label"],
                "detail": c["detail"],
            }
            for c in result["choices"]
        ]
        assert got == expect["choices"]
        assert pairs_are_distinct(result)
    else:
        assert result["target"] is None and result["choices"] == []
    if "unrecognised" in expect:
        assert result["unrecognised"] == expect["unrecognised"]


# -------------------------------------------------------------- the Done-when line
def test_hundred_phrases_resolve_or_disambiguate_without_a_wrong_silent_match(
    search: TestClient,
) -> None:
    entries = PHRASES["resolve_or_choose"]
    # The fixture cannot be thinned: exactly 100, 55 resolved and 45 choices.
    assert len(entries) == 100
    statuses = Counter(e["expect"]["status"] for e in entries)
    assert statuses == {"resolved": 55, "choose": 45}
    reasons = Counter(e["expect"]["reason"] for e in entries if e["expect"]["status"] == "choose")
    assert reasons["entity"] >= 12 and reasons["event"] >= 12 and reasons["market"] >= 12
    assert sum(1 for e in entries if e.get("pins")) >= 8
    resolved_markets = {e["expect"]["target"]["market"] for e in entries if "target" in e["expect"]}
    assert resolved_markets >= {
        "moneyline",
        "spread",
        "total",
        "points",
        "rebounds",
        "assists",
        "threes",
        "passing_yards",
        "rushing_yards",
        "receptions",
        "hits",
        "strikeouts",
        "shots",
    }
    failures = []
    for entry in entries:
        response = search.post(PATH, json=body(entry["q"], entry.get("pins")))
        assert response.status_code == 200, (entry["q"], response.text)
        try:
            _assert_matches(entry, response.json())
        except AssertionError as error:
            failures.append((entry["q"], str(error)[:300]))
    assert failures == []


# ------------------------------------------------------------------ the refusals
def test_refusals_say_so_and_name_no_target(search: TestClient) -> None:
    entries = PHRASES["refusals"]
    assert len(entries) == 42
    statuses = Counter(e["expect"]["status"] for e in entries)
    assert statuses == {"not_carried": 26, "unclear": 8, "no_match": 8}
    failures = []
    for entry in entries:
        response = search.post(PATH, json=body(entry["q"]))
        assert response.status_code == 200, (entry["q"], response.text)
        try:
            _assert_matches(entry, response.json())
        except AssertionError as error:
            failures.append((entry["q"], str(error)[:300]))
    assert failures == []
    first_half = search.post(PATH, json=body("Evander Tidewell first-half points")).json()
    assert first_half["reason"] == "part_of_game" and first_half["target"] is None


class _SpyProvider(SyntheticProvider):
    def __init__(self) -> None:
        super().__init__(seed=20260101, clock=lambda: FROZEN_NOW)
        self.reads: list[str] = []

    def list_players(self, *args: Any, **kwargs: Any) -> Any:
        self.reads.append("list_players")
        return super().list_players(*args, **kwargs)

    def list_teams(self, *args: Any, **kwargs: Any) -> Any:
        self.reads.append("list_teams")
        return super().list_teams(*args, **kwargs)

    def list_events(self, *args: Any, **kwargs: Any) -> Any:
        self.reads.append("list_events")
        return super().list_events(*args, **kwargs)


@pytest.fixture
def spied(make_app: AppFactory) -> Iterator[tuple[TestClient, _SpyProvider]]:
    spy = _SpyProvider()
    app = make_app(provider=spy)
    with TestClient(app) as client:
        switch_on(app)
        yield client, spy


def test_support_phrases_get_the_help_reply_and_no_lookup(
    spied: tuple[TestClient, _SpyProvider], caplog: pytest.LogCaptureFixture
) -> None:
    client, spy = spied
    assert len(PHRASES["support"]) == 4
    long_phrase = max(PHRASES["support"], key=lambda e: len(e["q"]))
    assert len(long_phrase["q"]) > 100
    assert safeguards.detect(long_phrase["q"][:80], today=FROZEN_NOW.date()).case is None
    spy.reads.clear()
    for entry in PHRASES["support"]:
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="oddvex.search"):
            response = client.post(PATH, json=body(entry["q"]))
        assert response.status_code == 200, response.text
        result = response.json()
        signals = safeguards.detect(entry["q"], today=FROZEN_NOW.date())
        assert (result["status"], result["reason"]) == ("support", entry["case"])
        assert result["explanation"] == safeguards.reply(signals)
        assert result["recognised"] == [] and result["target"] is None
        assert result["choices"] == []
        records = [r for r in caplog.records if r.getMessage() == "market_search_support_reply"]
        assert len(records) == 1
        assert records[0].case == entry["case"]  # type: ignore[attr-defined]
        assert records[0].signed_in is False  # type: ignore[attr-defined]
        for record in caplog.records:
            assert entry["q"] not in record.getMessage()
            assert entry["q"] not in json.dumps(record.__dict__, default=str)
    assert spy.reads == []


def test_length_limits_come_after_the_safeguards(search: TestClient) -> None:
    plain = "Evander Tidewell points " * 5
    too_long = search.post(PATH, json=body(plain[:120]))
    assert too_long.status_code == 422
    assert too_long.json()["error"]["code"] == "query_too_long"
    assert too_long.json()["error"]["message"] == (
        "Search reads up to 80 characters. Shorten it to a name and a market."
    )
    over = search.post(PATH, json=body("a" * 501))
    assert over.status_code == 422 and over.json()["error"]["code"] == "validation_error"
    ligatures = "\ufb03" * 30  # 30 characters that are 90 once normalised
    assert len(ligatures) <= 80
    response = search.post(PATH, json=body(ligatures))
    assert response.status_code == 422 and response.json()["error"]["code"] == "query_too_long"
    empty = search.post(PATH, json=body("?!"))
    assert empty.status_code == 422 and empty.json()["error"]["code"] == "empty_query"


def test_the_phrase_is_never_in_a_url(search: TestClient, provider: SyntheticProvider) -> None:
    assert search.get(PATH, params={"q": "Evander Tidewell points"}).status_code == 405
    operation = search.get("/openapi.json").json()["paths"][PATH]["post"]
    assert not any(p.get("in") == "query" for p in operation.get("parameters", []))
    ids = {p.id for p in provider.list_players()} | {t.id for t in provider.list_teams()}
    ids |= {e.id for e in provider.list_events()}
    href = re.compile(r"/app/(props|games)/([a-z0-9_]+)\?market=([a-z_]+)")
    for q in ("Evander Tidewell points", "tidewell points", "Tides spread", "Tides"):
        result = search.post(PATH, json=body(q)).json()
        targets = [result["target"]] if result["target"] else []
        targets += [c["target"] for c in result["choices"] if c["target"]]
        for target in targets:
            # Only catalogue ids and market keys: never the user's words.
            match = href.fullmatch(target["href"])
            assert match is not None and match.group(2) in ids, target["href"]
            assert match.group(3) == target["market"]
        for choice in result["choices"]:
            refine = choice["refine"]
            values = [refine["player_id"], refine["event_id"], *refine["team_id"]]
            assert all(v is None or v in ids for v in values), refine


def test_flag_off_is_404_and_reads_nothing(spied: tuple[TestClient, _SpyProvider]) -> None:
    client, spy = spied
    switch_on(client.app, enabled=False)  # type: ignore[arg-type]
    spy.reads.clear()
    for payload in (
        body("Evander Tidewell points"),
        {"player_id": "plr_nba_hct_1"},
        body("tidewell points", {"player_id": "not_a_player"}),
    ):
        response = client.post(PATH, json=payload)
        assert response.status_code == 404, response.text
        assert response.json()["error"] == {
            "code": "feature_disabled",
            "message": "This feature is not available",
            "details": {"flag": "market_search"},
        }
    assert spy.reads == []


def test_pins_must_apply_and_exist(search: TestClient) -> None:
    cases = [
        body("Tides Gales total", {"event_id": "evt_nba_20260314_0"}),  # a final game
        body("tidewell points", {"player_id": "plr_nba_irv_1"}),  # not a candidate
        body("Evander Tidewell points", {"event_id": "evt_nba_20260316_3"}),  # player phrase
        body("Tides spread", {"team_id": ["team_nba_cpr"]}),  # no open group
        body("Evander Tidewell points", {"team_id": ["team_nba_hct"]}),
    ]
    for payload in cases:
        response = search.post(PATH, json=payload)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["error"] == {
            "code": "invalid_choice",
            "message": "This choice is no longer available. Search again.",
        }
    extra = search.post(PATH, json={"q": "Tides", "unknown": 1})
    assert extra.status_code == 422
    three = search.post(PATH, json=body("Tides", {"team_id": ["a", "b", "c"]}))
    assert three.status_code == 422


def test_rate_limit(make_app: AppFactory) -> None:
    app = make_app(rate_limit_enabled=True, rate_limit_market_search_per_minute=2)
    with TestClient(app) as client:
        switch_on(app)
        for _ in range(2):
            assert client.post(PATH, json=body("Evander Tidewell points")).status_code == 200
        limited = client.post(PATH, json=body("Evander Tidewell points"))
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert int(limited.headers["Retry-After"]) >= 1


def test_the_largest_fixture_answer_is_small(search: TestClient) -> None:
    sizes = []
    for group in ("resolve_or_choose", "refusals"):
        for entry in PHRASES[group]:
            response = search.post(PATH, json=body(entry["q"], entry.get("pins")))
            sizes.append(len(response.content))
    # Recorded in docs/features/f13.md (the largest is the eight-way Tidewell choice).
    assert max(sizes) < 24_000


def test_events_are_read_only_when_a_team_is_named(
    spied: tuple[TestClient, _SpyProvider],
) -> None:
    client, spy = spied
    spy.reads.clear()
    assert client.post(PATH, json=body("Evander Tidewell points")).status_code == 200
    assert "list_events" not in spy.reads
    spy.reads.clear()
    assert client.post(PATH, json=body("Tides Kestrels spread")).status_code == 200
    assert spy.reads.count("list_events") == 1


# ------------------------------------------------------------------- foundations
@pytest.mark.parametrize("mode", ["quiet_user", "quiet_plan"])
def test_search_is_not_a_surface(make_app: AppFactory, mode: str) -> None:
    app = make_app()
    with TestClient(app) as client:
        switch_on(app)
        switch_on(app, "profile_settings")
        switch_on(app, "suppression_hook")
        assert "search_markets" not in price_bearing_operations(client.get("/openapi.json").json())
        headers = auth_headers(client)
        user_id = client.get("/v1/me", headers=headers).json()["id"]
        before = client.post(PATH, json=body("tidewell points"), headers=headers)
        make_quiet(app, user_id, mode, FROZEN_NOW)
        # The quiet is in force: a surface carries the header.
        assert client.get("/v1/events", headers=headers).headers["X-OddVex-Suppressed"]
        after = client.post(PATH, json=body("tidewell points"), headers=headers)
        assert before.status_code == after.status_code == 200
        assert "X-OddVex-Suppressed" not in after.headers
        assert after.json() == before.json()


def test_the_route_asks_the_entitlement_helper(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from oddvex_api.entitlements import catalog

    switch_on(admin_client.app)  # type: ignore[arg-type]
    assert admin_client.post(PATH, json=body("Evander Tidewell points")).status_code == 200
    admin = admin_headers(admin_client)
    set_flag(admin_client, admin, "premium_gating", True)
    monkeypatch.setitem(
        catalog.CATALOG,
        "market_search",
        catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
    )
    visitor = admin_client.post(PATH, json=body("Evander Tidewell points"))
    assert visitor.status_code == 401
    free = auth_headers(admin_client, "free@example.test")
    refused = admin_client.post(PATH, json=body("Evander Tidewell points"), headers=free)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "plan_required"
    premium = auth_headers(admin_client, "premium@example.test")
    user_id = admin_client.get("/v1/me", headers=premium).json()["id"]
    plan = admin_client.put(
        f"/v1/admin/users/{user_id}/plan", json={"plan": "premium"}, headers=admin
    )
    assert plan.status_code == 200, plan.text
    allowed = admin_client.post(PATH, json=body("Evander Tidewell points"), headers=premium)
    assert allowed.status_code == 200
    bad_token = admin_client.post(
        PATH, json=body("Evander Tidewell points"), headers={"Authorization": "Bearer nope"}
    )
    assert bad_token.status_code == 401
