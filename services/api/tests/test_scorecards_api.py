"""F12 Open Scorecards: the three public routes.

The flag and the entitlement, Quiet Mode, provenance that reproduces, the withholding
rules, the one consistent read, the counts beside the figures, the memory and size bounds,
the summary slots, and the errors. Every series is synthetic: written through the
builder's own writer (``tests/scorecard_support.py``).
"""

from __future__ import annotations

import json
import tracemalloc
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import anyio
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from oddvex_api.db import ScorecardGame, ScorecardRecord
from oddvex_api.entitlements import catalog
from oddvex_api.provenance.collector import MAX_PROVENANCE_BYTES, NO_PROVENANCE, Collector
from oddvex_api.scorecards import builder, router, service
from oddvex_api.scorecards.builder import GameRow, ScoredFlag
from oddvex_api.scorecards.signals import VALUE_FLAGS

from .conftest import AppFactory, auth_headers
from .provenance_support import carriers_of, failing_paths, set_flag_on
from .scorecard_support import (
    FLAGGED_MONEYLINE,
    STEP,
    T0,
    Desk,
    canonical,
    fixture_series,
    hand_flag,
    moneyline,
    rows_of,
    spread,
)
from .suppression_support import enable_hook, make_quiet, set_flag

INDEX = "/v1/scorecards"
PROVENANCE = {"provenance": "true"}
ROUTES = (
    INDEX,
    "/v1/scorecards/value_flags/series/1",
    "/v1/scorecards/value_flags/series/1/records",
)


def _series_url(series_id: int, tail: str = "") -> str:
    return f"/v1/scorecards/value_flags/series/{series_id}{tail}"


@pytest.fixture
def desk() -> Desk:
    return Desk(now=T0 + timedelta(days=3))


@pytest.fixture
def scorecards(make_app: AppFactory, desk: Desk) -> Iterator[TestClient]:
    """The app over the Desk provider with ``open_scorecards`` on."""
    app = make_app(provider=desk)
    with TestClient(app) as client:
        set_flag(app, "open_scorecards", True)
        yield client


def _db(client: TestClient) -> Session:
    return client.app.state.session_factory()  # type: ignore[attr-defined,no-any-return]


def _app(client: TestClient) -> FastAPI:
    return client.app  # type: ignore[return-value]


# ---------------------------------------------------------------- writing series
def _write_games(
    session: Session, records_per_game: list[int], provider_name: str = "synthetic", start: int = 0
) -> int:
    """A series of the current versions (created if needed) with one game per entry,
    each holding that many home moneyline / away spread records at consensus 0.5, all
    with a close and a result; returns the series id (committed)."""
    series = builder.current_series(session, VALUE_FLAGS, provider_name, T0)
    assert series is not None
    now = T0 + timedelta(days=2)
    from oddvex_api.provenance.records import Recorder

    recorder = Recorder(now)
    even = moneyline(-110, -110)
    for offset, count in enumerate(records_per_game):
        g = start + offset
        at = T0 + timedelta(hours=1, minutes=g)
        flags = []
        for k in range(count):
            if k == 0:
                flag = hand_flag(
                    "moneyline",
                    "home|away",
                    "home",
                    None,
                    FLAGGED_MONEYLINE,
                    [("northline", "open", 30, even), ("cardinal", "open", 30, even)],
                    (100, 98) if g % 2 else (95, 99),
                    at,
                )
            else:
                line = -1.5 - k
                flag = hand_flag(
                    "spread", "home|away", "away", line,
                    [
                        ("northline", "open", 30, spread(line)),
                        ("cardinal", "open", 30, spread(line)),
                        ("summit", "open", 30, spread(line, -125, 105)),
                    ],
                    [(b, "open", 30, spread(line)) for b in ("northline", "cardinal")],
                    (100, 98), at,
                )  # fmt: skip
            outputs, record = recorder.run("scorecard.value_flag", "flag", flag)
            assert record is not None
            flags.append(ScoredFlag(flag["market"], flag["outcome"].title(), at, outputs, record))
        builder.append_scored_game(
            session,
            series,
            GameRow(
                event_id=f"api_game_{g}",
                league="nba",
                home_team_id="team_nba_home",
                away_team_id="team_nba_away",
                start_time=at + timedelta(minutes=30),
                status="scored",
                first_captured_at=at - timedelta(hours=10),
                scored_at=now + timedelta(minutes=g),
                closing_captured_at=at + STEP,
                captures_read=10,
                outcome_checks=40,
                final_home=100 if g % 2 else 95,
                final_away=98 if g % 2 else 99,
            ),
            flags,
        )
        session.commit()
    return series.id


# ---------------------------------------------------------------- flag and entitlement
def test_with_the_flag_off_every_route_is_404_after_one_statement(
    make_app: AppFactory, desk: Desk
) -> None:
    app = make_app(provider=desk)
    with TestClient(app) as client:
        for route in ROUTES:
            statements: list[str] = []

            def record(*args: Any, into: list[str] = statements) -> None:
                into.append(str(args[2]))

            event.listen(app.state.engine, "before_cursor_execute", record)
            try:
                response = client.get(route)
            finally:
                event.remove(app.state.engine, "before_cursor_execute", record)
            assert response.status_code == 404, route
            assert response.json()["error"]["code"] == "feature_disabled"
            assert len(statements) == 1 and "feature_flags" in statements[0], statements


def test_open_to_visitors_with_gating_on_and_403_when_the_catalog_says_so(
    scorecards: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag(_app(scorecards), "premium_gating", True)
    assert scorecards.get(INDEX).status_code == 200  # a visitor, not signed in
    headers = auth_headers(scorecards)
    assert scorecards.get(INDEX, headers=headers).status_code == 200
    monkeypatch.setitem(
        catalog.CATALOG,
        "scorecards",
        catalog.Feature(
            free=catalog.NOT_INCLUDED,
            premium=catalog.Entitlement(True),
            pro=catalog.Entitlement(True),
        ),
    )
    for caller, plan in ((None, None), (headers, "free")):
        response = scorecards.get(INDEX, headers=caller)
        assert response.status_code == 403
        error = response.json()["error"]
        assert error["code"] == "plan_required"
        assert error["details"] == {
            "feature": "scorecards",
            "plan": plan,
            "required_plan": "premium",
        }


# ---------------------------------------------------------------- Quiet Mode
def test_a_quiet_viewer_gets_no_figures_and_takes_no_summary_slot(
    scorecards: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _app(scorecards)
    with _db(scorecards) as db:
        series_id = _write_games(db, [1, 2])
    enable_hook(app)
    headers = auth_headers(scorecards)
    me = scorecards.get("/v1/me", headers=headers).json()
    make_quiet(app, str(me["id"]), "quiet_user", T0 + timedelta(days=3))
    app.state.scorecard_summary_slots = anyio.Semaphore(0)  # every slot taken
    monkeypatch.setattr(router, "SUMMARY_WAIT_SECONDS", 0.05)
    quiet = scorecards.get(_series_url(series_id), headers=headers)
    assert quiet.status_code == 200 and quiet.headers["X-OddVex-Suppressed"] == "user"
    body = quiet.json()
    assert body["summary"] is None and body["abstentions"]["games_scored"] == 2
    page = scorecards.get(_series_url(series_id, "/records"), headers=headers)
    assert page.json()["records"] == [] and page.json()["next_before"] is None
    # a visitor is never quiet, so it needs a slot
    assert scorecards.get(_series_url(series_id)).status_code == 429


# ---------------------------------------------------------------- provenance
def test_every_number_reproduces_from_its_provenance(scorecards: TestClient) -> None:
    set_flag_on(scorecards)
    with _db(scorecards) as db:
        series_id = fixture_series(db).id
    doc = scorecards.get("/openapi.json").json()
    detail = scorecards.get(_series_url(series_id), params=PROVENANCE)
    page = scorecards.get(_series_url(series_id, "/records"), params={**PROVENANCE, "limit": 100})
    assert detail.status_code == page.status_code == 200
    found = carriers_of(doc, "series", "get_scorecard_series", detail.json())
    assert [c.model for c in found] == ["ScorecardSummaryOut"]
    records = carriers_of(doc, "records", "list_scorecard_records", page.json())
    assert len(records) == 64 and {c.model for c in records} == {"ScorecardRecordOut"}
    for carrier in [*found, *records]:
        assert failing_paths(doc, carrier) == set(), carrier.where
    # the default answer is the same without the provenance members
    plain = scorecards.get(_series_url(series_id)).json()
    with_prov = detail.json()
    with_prov["summary"].pop("provenance")
    assert plain == with_prov


def _provenance(out: Any) -> dict[str, Any]:
    body = out.model_dump(mode="json", exclude_none=True)
    return body["provenance"]  # type: ignore[no-any-return]


def test_a_record_that_no_longer_describes_its_row_is_not_claimed(
    scorecards: TestClient,
) -> None:
    with _db(scorecards) as db:
        series_id = _write_games(db, [1])
        [row] = rows_of(db, ScorecardRecord, series_id=series_id)
        [game] = rows_of(db, ScorecardGame, series_id=series_id)
        desk = _app(scorecards).state.provider
        books = {b.id: b.name for b in desk.list_sportsbooks()}
        assert service.record_holds(row)
        claimed = _provenance(service.record_out(row, game, desk, books, Collector(T0)))
        assert not [f for f in claimed["fields"].values() if "unrecorded" in f]
        # what an older release editing the row could leave (the table refuses it now)
        db.expunge(row)
        row.clv = 0.5
        assert not service.record_holds(row)
        marked = _provenance(service.record_out(row, game, desk, books, Collector(T0)))
    assert marked["calls"] == []
    assert {p: f["unrecorded"] for p, f in marked["fields"].items()} == dict.fromkeys(
        service.RECORD_BIND, "stored_value_differs"
    )


# ---------------------------------------------------------------- withholding
@pytest.mark.parametrize(
    ("per_game", "shown"),
    [
        ([1] * 29, False),  # 29 records in 29 games
        ([1] * 30, True),  # 30 in 30
        ([2] * 11 + [1] * 18, False),  # 40 records, 29 games
    ],
)
def test_figures_are_withheld_below_30_records_or_30_games(
    scorecards: TestClient, per_game: list[int], shown: bool
) -> None:
    with _db(scorecards) as db:
        series_id = _write_games(db, per_game)
    summary = scorecards.get(_series_url(series_id)).json()["summary"]
    assert summary["records"] == sum(per_game) and summary["games"] == len(per_game)
    for name in ("mean_clv", "beat_close_rate", "mean_edge_at_flag"):
        figure = summary[name]
        assert (figure["sample_size"], figure["games"]) == (sum(per_game), len(per_game))
        assert (figure["value"] is not None) is shown, name
        assert (figure["ci_low"] is not None) is shown and (figure["ci_high"] is not None) is shown


# ---------------------------------------------------------------- one consistent read
def test_a_game_committed_during_a_request_is_in_no_part_of_the_answer(
    scorecards: TestClient,
) -> None:
    app = _app(scorecards)
    with _db(scorecards) as db:
        series_id = _write_games(db, [1] * 30)
    state = {"bound_read": False, "done": False}

    def bound_read(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if "max(scorecard_games.id)" in statement:
            state["bound_read"] = True

    def late_game(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if state["done"] or not state["bound_read"]:
            return
        state["done"] = True  # after G is read, before the next statement: a game commits
        with Session(app.state.engine) as other:
            _write_games(other, [3], start=30)

    event.listen(app.state.engine, "after_cursor_execute", bound_read)
    event.listen(app.state.engine, "before_cursor_execute", late_game)
    try:
        body = scorecards.get(_series_url(series_id)).json()
    finally:
        event.remove(app.state.engine, "after_cursor_execute", bound_read)
        event.remove(app.state.engine, "before_cursor_execute", late_game)
    assert state["done"]
    with _db(scorecards) as db:
        assert len(rows_of(db, ScorecardGame, series_id=series_id)) == 31
    assert body["series"]["games_considered"] == 30
    assert body["abstentions"]["games_scored"] == 30
    assert body["summary"]["records"] == 30 and body["summary"]["games"] == 30
    assert body["as_of"] == "2026-03-22T12:29:00Z"  # game 30 of 30 (minute 29)
    after = scorecards.get(_series_url(series_id)).json()
    assert after["summary"]["records"] == 33 and after["series"]["games_considered"] == 31


def test_the_counts_beside_the_figures_are_the_summary_outputs(scorecards: TestClient) -> None:
    with _db(scorecards) as db:
        series_id = fixture_series(db).id
    body = scorecards.get(_series_url(series_id)).json()
    summary = body["summary"]
    assert (summary["records"], summary["games"]) == (64, 34)
    assert body["series"]["records"] == summary["records"]
    assert body["series"]["games_with_records"] == summary["games"]
    assert body["abstentions"]["games_scored"] == body["series"]["games_considered"] == 34
    listed = scorecards.get(INDEX).json()["signals"][0]["series"][0]
    assert (listed["records"], listed["games_with_records"]) == (64, 34)
    assert summary["mean_clv"]["value"] is not None
    results = summary["results"]
    assert sum(results.values()) == summary["records"]


# ---------------------------------------------------------------- bounds
def _bulk_series(session: Session, records: int, per_game: int) -> int:
    """A series of ``records`` rows written with a core insert (the summary reads the
    copied columns, never the record JSON): one game per ``per_game`` records."""
    series = builder.current_series(session, VALUE_FLAGS, "synthetic", T0)
    assert series is not None
    games = []
    for g in range(records // per_game):
        games.append(
            {
                "series_id": series.id,
                "event_id": f"bulk_{g}",
                "league": "nba",
                "home_team_id": "h",
                "away_team_id": "a",
                "start_time": T0,
                "status": "scored",
                "first_captured_at": T0,
                "scored_at": T0 + timedelta(seconds=g),
                "closing_captured_at": T0,
                "record_count": per_game,
                **dict.fromkeys(
                    (
                        "captures_read",
                        "captures_skipped",
                        "capture_gaps",
                        "outcome_checks",
                        "outcome_abstentions",
                        "over_cap",
                        "flag_errors",
                    ),
                    0,
                ),
            }
        )
    session.execute(insert(ScorecardGame), games)
    ids = [g.id for g in rows_of(session, ScorecardGame, series_id=series.id)]
    rows = []
    for n in range(records):
        rows.append(
            {
                "series_id": series.id,
                "game_id": ids[n // per_game],
                "event_id": f"bulk_{n // per_game}",
                "league": "nba",
                "market": "moneyline",
                "outcome_key": "home",
                "outcome_name": "Home",
                "sportsbook_id": "summit",
                "flagged_at": T0,
                "consensus_probability": 0.3 + (n % 40) / 100,
                "edge": 0.01 + (n % 7) / 1000,
                "clv": None if n % 11 == 0 else (n % 9 - 4) / 1000,
                "closing_reason": "no_closing_capture" if n % 11 == 0 else None,
                "result": ("won", "lost", "push", None)[n % 4],
                "record": {},
            }
        )
    session.execute(insert(ScorecardRecord), rows)
    session.commit()
    return series.id


def test_a_full_series_summary_stays_within_its_memory_and_provenance_budgets(
    scorecards: TestClient,
) -> None:
    """20,000 records (``MAX_SERIES_RECORDS``) in 1,000 games: the summary's peak Python
    allocation under 16 MB, its provenance under the 4 MiB budget."""
    from oddvex_api.scorecards import signals as rules

    desk = _app(scorecards).state.provider
    with _db(scorecards) as db:
        series_id = _bulk_series(db, rules.MAX_SERIES_RECORDS, 20)
        series = service.find(db, VALUE_FLAGS, "synthetic", series_id)
        assert series is not None
        tracemalloc.start()
        try:
            out = service.series_detail(db, desk, VALUE_FLAGS, series, NO_PROVENANCE)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        print(f"summary of 20,000 records: peak {peak / 2**20:.1f} MiB")
        assert out.summary is not None and out.summary.records == rules.MAX_SERIES_RECORDS
        assert peak < 16 * 2**20, peak
        prov = Collector(T0)
        traced = service.series_detail(db, desk, VALUE_FLAGS, series, prov)
    assert traced.summary is not None
    size = len(json.dumps(_provenance(traced.summary)))
    assert size < MAX_PROVENANCE_BYTES, size
    print(f"its provenance: {size / 2**20:.2f} MiB")
    # and the route answers it
    set_flag_on(scorecards)
    assert scorecards.get(_series_url(series_id), params=PROVENANCE).status_code == 200


def test_a_page_of_100_records_quoted_by_20_books_stays_under_1_mb(
    scorecards: TestClient,
) -> None:
    from oddvex_api.provenance.records import Recorder

    with _db(scorecards) as db:
        series = builder.current_series(db, VALUE_FLAGS, "synthetic", T0)
        assert series is not None
        recorder = Recorder(T0 + timedelta(days=1))
        books = [f"book_{n:02d}" for n in range(19)]
        for g in range(5):
            at = T0 + timedelta(minutes=g)
            flags = []
            for k in range(20):
                line = -1.5 - k
                quotes = [(b, "open", 30, spread(line)) for b in books]
                quotes.append(("summit", "open", 30, spread(line, -125, 105)))
                flag = hand_flag("spread", "home|away", "away", line, quotes, quotes, (100, 98), at)
                outputs, record = recorder.run("scorecard.value_flag", "flag", flag)
                assert record is not None
                flags.append(ScoredFlag("spread", "Away", at, outputs, record))
            builder.append_scored_game(
                db,
                series,
                GameRow(
                    event_id=f"wide_{g}",
                    league="nba",
                    home_team_id="team_nba_home",
                    away_team_id="team_nba_away",
                    start_time=at,
                    status="scored",
                    first_captured_at=at,
                    scored_at=at,
                ),
                flags,
            )
            db.commit()
        series_id = series.id
    page = scorecards.get(_series_url(series_id, "/records"), params={"limit": 100})
    assert len(page.json()["records"]) == 100
    assert len(page.content) < 2**20, len(page.content)
    print(f"a page of 100 records, 20 books: {len(page.content) / 1024:.0f} KiB")
    set_flag_on(scorecards)
    traced = scorecards.get(_series_url(series_id, "/records"), params={**PROVENANCE, "limit": 100})
    assert traced.status_code == 200
    assert len(traced.content) < MAX_PROVENANCE_BYTES + 2**20, len(traced.content)
    print(f"with provenance: {len(traced.content) / 2**20:.2f} MiB")


def test_a_summary_with_every_slot_taken_answers_429_and_releases_its_slot(
    scorecards: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _app(scorecards)
    with _db(scorecards) as db:
        series_id = _write_games(db, [1])
    monkeypatch.setattr(router, "SUMMARY_WAIT_SECONDS", 0.05)
    app.state.scorecard_summary_slots = anyio.Semaphore(0)
    busy = scorecards.get(_series_url(series_id))
    assert busy.status_code == 429 and busy.headers["Retry-After"] == "1"
    assert busy.json()["error"]["code"] == "scorecards_busy"
    # the records and the index take no slot
    assert scorecards.get(_series_url(series_id, "/records")).status_code == 200
    assert scorecards.get(INDEX).status_code == 200
    slots = anyio.Semaphore(app.state.settings.scorecard_summaries_at_once)
    app.state.scorecard_summary_slots = slots
    for _ in range(3):
        assert scorecards.get(_series_url(series_id)).status_code == 200
    assert slots.value == app.state.settings.scorecard_summaries_at_once


# ---------------------------------------------------------------- errors and paging
def test_unknown_signal_another_providers_series_and_paging(scorecards: TestClient) -> None:
    with _db(scorecards) as db:
        series_id = fixture_series(db).id
        other = builder.current_series(db, VALUE_FLAGS, "elsewhere", T0)
        assert other is not None
        db.commit()
        other_id = other.id
    assert scorecards.get(f"/v1/scorecards/not_a_signal/series/{series_id}").status_code == 422
    for url in (_series_url(other_id), _series_url(other_id, "/records"), _series_url(999)):
        response = scorecards.get(url)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "scorecard_series_not_found"
    listed = scorecards.get(INDEX).json()["signals"][0]["series"]
    assert [s["id"] for s in listed] == [series_id]  # only the running provider's
    first = scorecards.get(_series_url(series_id, "/records")).json()
    assert len(first["records"]) == 50 and first["next_before"] == first["records"][-1]["id"]
    ids = [r["id"] for r in first["records"]]
    assert ids == sorted(ids, reverse=True)
    second = scorecards.get(
        _series_url(series_id, "/records"), params={"before": first["next_before"]}
    ).json()
    assert len(second["records"]) == 14 and second["next_before"] is None
    assert max(r["id"] for r in second["records"]) < min(ids)
    for bad in ({"limit": 0}, {"limit": 101}, {"before": 0}):
        assert scorecards.get(_series_url(series_id, "/records"), params=bad).status_code == 422


def test_the_index_of_an_empty_archive_and_a_canonical_body(scorecards: TestClient) -> None:
    body = scorecards.get(INDEX).json()
    assert body["as_of"] is None and body["data_mode"] == "synthetic"
    [signal] = body["signals"]
    assert signal["key"] == "value_flags" and signal["series"] == []
    assert canonical(body) == canonical(scorecards.get(INDEX).json())
