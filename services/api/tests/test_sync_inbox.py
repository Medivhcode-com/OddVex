"""Sync and settlement inbox (F02).

Done when "seeded gap, duplicate and mis-grade fixtures each raise exactly one exception,
and a confirmed correction is audited and reversible". The first four tests are line 1,
the next four line 2; the rest support them. Every scenario is synthetic
(``data/fixtures/sync_inbox/scenarios.json``) and replayed through the public API; the
clock is the frozen test clock and detection reads none.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import undefer

from oddvex_api.bets.service import settle_record_holds
from oddvex_api.db import (
    AuditLog,
    Bet,
    BetLeg,
    EntitlementUse,
    SyncImportRun,
    SyncInboxResolution,
    SyncSourceRecord,
    User,
)
from oddvex_api.entitlements import uses
from oddvex_api.inbox import corrections, detect, limits
from oddvex_api.inbox.schemas import InboxKind
from oddvex_api.inbox.snapshot import (
    BetRow,
    ConnectionRow,
    LedgerSnapshot,
    LegKey,
    SourceRow,
    digest,
)
from oddvex_api.textnorm import fold

from .conftest import AppFactory, SettingsFactory, auth_headers
from .sync_inbox_support import (
    SCENARIOS,
    World,
    build_world,
    by_kind,
    enable,
    oddvex_bet_ids,
    scenario_world,
)

Row = dict[str, Any]


@pytest.fixture
def world_of(make_settings: SettingsFactory) -> Iterator[Any]:
    """``world_of(name, **kwargs)``: a fresh app with the named scenario replayed."""
    opened: list[Iterator[World]] = []

    def open_world(name: str, **kwargs: Any) -> World:
        generator = scenario_world(make_settings, name, **kwargs)
        opened.append(generator)
        return next(generator)

    yield open_world
    for generator in opened:
        generator.close()


def _rows(world: World, bet_id: str) -> tuple[Row, list[Row]] | None:
    """Every column of the bet and of each of its legs, read through a session."""
    with world.app.state.session_factory() as db:
        bet = db.scalar(
            select(Bet)
            .where(Bet.id == bet_id)
            .options(undefer(Bet.price_record), undefer(Bet.settle_record))
        )
        if bet is None:
            return None
        bet_row = {c.key: getattr(bet, c.key) for c in Bet.__table__.columns}
        legs = [
            {c.key: getattr(leg, c.key) for c in BetLeg.__table__.columns}
            for leg in db.scalars(
                select(BetLeg).where(BetLeg.bet_id == bet_id).order_by(BetLeg.position)
            )
        ]
        return bet_row, legs


def _audit(world: World, action: str) -> list[AuditLog]:
    with world.app.state.session_factory() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _resolutions(world: World) -> list[SyncInboxResolution]:
    with world.app.state.session_factory() as db:
        return list(db.scalars(select(SyncInboxResolution)))


def _signature(world: World, inbox: dict[str, Any]) -> list[tuple[Any, ...]]:
    """The exceptions named by what is the same in every database: kind, external ids,
    the fixture keys of hand-entered bets, and dates."""
    names = {v: k for k, v in world.manual.items()}
    out = []
    for e in inbox["exceptions"]:
        refs = tuple(
            b["external_bet_id"] or names.get(b["bet_id"], b["bet_id"]) for b in e["oddvex"]["bets"]
        )
        dates = (e["dates"]["from_date"], e["dates"]["to_date"]) if e["dates"] else None
        out.append((e["kind"], refs, dates))
    return out


# =========================================================================== line 1
def test_seeded_gap_raises_exactly_one_exception(world_of: Any) -> None:
    world = world_of("gap")
    inbox = world.inbox()
    assert inbox["counts"] == {"gap": 1, "duplicate": 0, "grading": 0}
    assert len(inbox["exceptions"]) == 1
    (gap,) = inbox["exceptions"]
    assert gap["kind"] == "gap"
    assert gap["dates"] == {"from_date": "2026-01-25", "to_date": "2026-01-28"}
    assert gap["connection_id"] == world.connection_id
    assert gap["actions"] == ["dismiss"] and gap["correction_text"] is None
    assert gap["oddvex"]["summary"] == (
        "OddVex holds no bets from this account placed on these dates. You entered 1 bet by "
        "hand on these dates at the sportsbook this account imports from."
    )
    (account,) = inbox["accounts"]
    assert account["coverage_state"] == "checked"
    assert account["coverage"] == [
        {"from_date": "2026-01-29", "to_date": "2026-02-14"},
        {"from_date": "2026-01-05", "to_date": "2026-01-24"},
    ]
    # A third import that covers the hole: the dates come from the stored coverage.
    world.sync()
    after = world.inbox()
    assert after["counts"]["gap"] == 0 and after["exceptions"] == []
    assert after["accounts"][0]["coverage"] == [
        {"from_date": "2026-01-05", "to_date": "2026-02-14"}
    ]


def test_seeded_duplicate_raises_exactly_one_exception(world_of: Any) -> None:
    world = world_of("duplicate")
    inbox = world.inbox()
    assert inbox["counts"] == {"gap": 0, "duplicate": 1, "grading": 0}
    (dup,) = inbox["exceptions"]
    imported = world.bet_id("fx-dup-0001")
    assert oddvex_bet_ids(dup) == [imported, world.manual["hand-dup-copy"]]
    decoys = {v for k, v in world.manual.items() if "decoy" in k}
    # Window, stake, book, market, price, leg count, and (each placed nearer the imported
    # bet than the copy) league only and event only. The line-only decoy is the other side
    # of the imported spread fx-dup-0002 (-1.5 against +1.5), which has no copy.
    assert len(decoys) == 9
    named = {
        b["bet_id"]
        for e in inbox["exceptions"]
        for side in ("source", "oddvex")
        for b in e[side]["bets"]
    }
    assert not named & decoys
    # The source side is what the source sent, and nothing only OddVex holds.
    (source_bet,) = dup["source"]["bets"]
    assert source_bet["origin"] == "source" and source_bet["bet_id"] is None
    assert source_bet["external_bet_id"] == "fx-dup-0001"
    assert source_bet["profit"] is None and source_bet["settled_by"] is None
    assert source_bet["payout"] == 43.52 and source_bet["stake"] == 25.0
    assert dup["source"]["as_of"] is not None
    assert dup["actions"] == ["correct", "dismiss"]


def test_hand_entered_bets_at_another_book_are_not_counted_in_a_gap(world_of: Any) -> None:
    """The gap sentence counts hand-entered bets only at the books the account's imported
    bets are from: a bet entered by hand at another book on those dates is left out."""
    world = world_of("gap")
    world.add_manual(
        {
            "ref": "hand-gap-other-book",
            "bet_type": "straight",
            "stake": 10.0,
            "sportsbook": "Kestrel Bets (synthetic)",
            "placed_at": "2026-01-27T18:00:00Z",
            "legs": [{"selection": "Over 8.5", "market": "total", "odds": -110}],
        }
    )
    (gap,) = world.inbox()["exceptions"]
    assert gap["oddvex"]["summary"] == (
        "OddVex holds no bets from this account placed on these dates. You entered 1 bet by "
        "hand on these dates at the sportsbook this account imports from."
    )


def test_parlay_legs_entered_in_another_order_are_one_duplicate(
    make_settings: SettingsFactory,
) -> None:
    """A parlay entered by hand with its legs in another order than the import is still
    paired: legs are compared as a set, through the API."""
    legs = [
        {
            "selection": "Northgate Gales ML",
            "market": "moneyline",
            "league": "nba",
            "event": "Northgate Gales at Larkspur Bay Herons",
            "american": -120,
            "result": None,
        },
        {
            "selection": "Over 44.5",
            "market": "total",
            "league": "nfl",
            "event": "Frostholm Glaciers at Thornfield Stags",
            "line": "44.5",
            "american": -110,
            "result": None,
        },
    ]
    page = {
        "coverage": ["2026-01-29", "2026-02-14"],
        "bets": [
            {
                "id": "fx-order-0001",
                "type": "parlay",
                "stake": "10.00",
                "legs": legs,
                "placed_at": "2026-02-03T18:00:00Z",
                "result": None,
                "payout": None,
                "settled_at": None,
            }
        ],
    }
    for world in build_world(make_settings, [page]):
        world.sync()
        copy = world.add_manual(
            {
                "ref": "hand-order-copy",
                "bet_type": "parlay",
                "stake": 10.0,
                "sportsbook": "Lanternfish Sportsbook (synthetic)",
                "placed_at": "2026-02-03T19:00:00Z",
                "legs": [
                    {
                        "selection": leg["selection"],
                        "market": leg["market"],
                        "league": leg["league"],
                        "event_label": leg["event"],
                        **({"line": float(leg["line"])} if "line" in leg else {}),
                        "odds": leg["american"],
                    }
                    for leg in reversed(legs)
                ],
            }
        )
        inbox = world.inbox()
        assert inbox["counts"] == {"gap": 0, "duplicate": 1, "grading": 0}
        (dup,) = inbox["exceptions"]
        assert oddvex_bet_ids(dup) == [world.bet_id("fx-order-0001"), copy]


def test_seeded_misgrade_raises_exactly_one_exception(world_of: Any) -> None:
    world = world_of("misgrade")
    inbox = world.inbox()
    assert inbox["counts"] == {"gap": 0, "duplicate": 0, "grading": 1}
    (grading,) = inbox["exceptions"]
    assert oddvex_bet_ids(grading) == [world.bet_id("fx-grade-0001")]
    assert grading["source"]["summary"] == "The source recorded this bet as won, payout $47.73."
    assert grading["oddvex"]["summary"] == "Your OddVex record says lost, payout $0.00."
    assert grading["correction_text"] == (
        "Record this bet as the source did: won, payout $47.73. You can undo this."
    )
    (source_bet,) = grading["source"]["bets"]
    assert (source_bet["origin"], source_bet["result"], source_bet["payout"]) == (
        "source",
        "won",
        47.73,
    )
    assert source_bet["profit"] is None and source_bet["settled_by"] is None
    (odd,) = grading["oddvex"]["bets"]
    assert (odd["result"], odd["payout"], odd["profit"], odd["settled_by"]) == (
        "lost",
        0.0,
        -25.0,
        "user",
    )


def test_combined_fixture_raises_one_per_case_deterministically(
    world_of: Any, make_settings: SettingsFactory
) -> None:
    world = world_of("combined")
    first = world.inbox()
    assert first["counts"] == {"gap": 1, "duplicate": 1, "grading": 1}
    assert [e["kind"] for e in first["exceptions"]] == ["gap", "duplicate", "grading"]
    expected = [
        ("gap", (), ("2026-01-25", "2026-01-28")),
        ("duplicate", ("fx-dup-0001", "hand-dup-copy"), None),
        ("grading", ("fx-grade-0001",), None),
    ]
    assert _signature(world, first) == expected
    assert world.inbox() == first
    # A second database: random ids differ, the result does not.
    other = world_of("combined", email="grace@example.test")
    again = other.inbox()
    assert _signature(other, again) == expected
    assert [e["id"] for e in again["exceptions"]] != [e["id"] for e in first["exceptions"]]


# =========================================================================== line 2
def test_grading_correction_is_audited_and_reversible(world_of: Any) -> None:
    world = world_of("misgrade")
    world.flag(True, "calculation_provenance")
    bet_id = world.bet_id("fx-grade-0001")
    before = _rows(world, bet_id)
    (exception,) = world.inbox()["exceptions"]

    resolution = world.act(exception["id"], "correct")

    with world.app.state.session_factory() as db:
        bet = db.scalar(select(Bet).where(Bet.id == bet_id).options(undefer(Bet.settle_record)))
        assert bet is not None
        assert (bet.status, bet.result, bet.settled_by) == ("settled", "won", "user")
        assert (Decimal(bet.payout or 0), Decimal(bet.profit or 0)) == (
            Decimal("47.73"),
            Decimal("22.73"),
        )
        assert bet.settle_record is not None
        assert bet.settle_record["method"] == "tracker.imported_settlement"
        assert settle_record_holds(bet, bet.settle_record)
        assert [leg.result for leg in bet.legs] == ["won"]
    (row,) = _resolutions(world)
    assert row.id == resolution["id"] and row.action == "correct" and row.restore
    assert resolution["change"]["before"]["result"] == "lost"
    assert resolution["change"]["after"]["result"] == "won"
    assert resolution["change"]["after"]["payout"] == 47.73
    assert resolution["can_revert"] is True
    (audit,) = _audit(world, "inbox.correct")
    assert audit.details is not None
    assert audit.details["resolution_id"] == row.id
    assert audit.details["exception_id"] == exception["id"]
    assert (audit.entity_type, audit.entity_id) == ("bet", bet_id)
    assert world.inbox()["exceptions"] == []

    reverted = world.revert(resolution["id"])

    assert reverted["reverted_at"] is not None and reverted["can_revert"] is False
    after = _rows(world, bet_id)
    assert before is not None and after is not None
    del before[0]["updated_at"], after[0]["updated_at"]
    assert after == before
    (audit,) = _audit(world, "inbox.revert")
    assert audit.details is not None and audit.details["resolution_id"] == row.id
    (row,) = _resolutions(world)
    assert row.restore is None and row.reverted_at is not None
    assert [e["id"] for e in world.inbox()["exceptions"]] == [exception["id"]]
    world.revert(resolution["id"], status=409)


def test_duplicate_correction_is_audited_and_reversible(world_of: Any) -> None:
    world = world_of("duplicate")
    world.flag(True, "calculation_provenance")
    copy = world.manual["hand-dup-copy"]
    imported = world.bet_id("fx-dup-0001")
    copy_before, imported_before = _rows(world, copy), _rows(world, imported)
    (exception,) = world.inbox()["exceptions"]

    resolution = world.act(exception["id"], "correct")

    assert _rows(world, copy) is None
    assert _rows(world, imported) == imported_before
    assert resolution["bet_id"] == copy and resolution["other_bet_id"] == imported
    assert resolution["change"]["before"]["bet_id"] == copy
    assert resolution["change"]["after"] is None
    (audit,) = _audit(world, "inbox.correct")
    assert audit.details is not None and audit.details["resolution_id"] == resolution["id"]
    assert world.inbox()["exceptions"] == []

    world.revert(resolution["id"])

    assert _rows(world, copy) == copy_before  # every column, created_at and updated_at too
    assert _rows(world, imported) == imported_before
    assert len(_audit(world, "inbox.revert")) == 1
    assert [e["id"] for e in world.inbox()["exceptions"]] == [exception["id"]]


def test_revert_refuses_when_the_bet_changed(world_of: Any) -> None:
    world = world_of("misgrade")
    (exception,) = world.inbox()["exceptions"]
    resolution = world.act(exception["id"], "correct")
    world.settle("fx-grade-0001", {"result": "push", "settled_at": "2026-01-12T00:00:00Z"})
    bet_id = world.bet_id("fx-grade-0001")
    changed = _rows(world, bet_id)
    response = world.revert(resolution["id"], status=409)
    assert response["error"]["code"] == "record_changed"
    assert _rows(world, bet_id) == changed
    (row,) = _resolutions(world)
    assert row.reverted_at is None and row.restore is not None


def test_revert_refuses_a_leg_level_change_with_the_same_bet_fields(world_of: Any) -> None:
    """A parlay corrected from the source's amount, then re-settled by its legs to the same
    result, payout, profit and time: only the legs (and the record) differ."""
    world = world_of("corrections")
    bet_id = world.bet_id("fx-fix-0003")
    target = next(e for e in world.inbox()["exceptions"] if oddvex_bet_ids(e) == [bet_id])
    resolution = world.act(target["id"], "correct")
    corrected = world.bet(bet_id)
    assert [leg["result"] for leg in corrected["legs"]] == [None, None]
    legs = [{"leg_id": leg["id"], "result": "won"} for leg in corrected["legs"]]
    resettled = world.settle(
        "fx-fix-0003", {"leg_results": legs, "settled_at": corrected["settled_at"]}
    )
    for field in ("status", "result", "payout", "profit", "settled_at", "settled_by"):
        assert resettled[field] == corrected[field], field
    response = world.revert(resolution["id"], status=409)
    assert response["error"]["code"] == "record_changed"
    assert [leg["result"] for leg in world.bet(bet_id)["legs"]] == ["won", "won"]


# ======================================================================= supporting
def test_flag_off_routes_404_and_import_records_nothing(make_settings: SettingsFactory) -> None:
    scenario = SCENARIOS["misgrade"]
    for world in build_world(make_settings, scenario["pages"], flag_on=False):
        world.replay(scenario["steps"])
        client, headers = world.client, world.headers
        some_id = "grading_" + "0" * 32
        for method, path in (
            ("get", "/v1/sync/inbox"),
            ("post", f"/v1/sync/inbox/exceptions/{some_id}/correct"),
            ("post", f"/v1/sync/inbox/exceptions/{some_id}/dismiss"),
            ("get", "/v1/sync/inbox/resolutions"),
            ("post", f"/v1/sync/inbox/resolutions/{'0' * 32}/revert"),
        ):
            response = client.request(method, path, headers=headers)
            assert response.status_code == 404, path
            assert response.json()["error"]["code"] == "feature_disabled"
            # A visitor gets the same answer while the flag is off.
            assert client.request(method, path).status_code == 404
        with world.app.state.session_factory() as db:
            assert db.scalars(select(SyncSourceRecord)).all() == []
            runs = db.scalars(select(SyncImportRun)).all()
            assert len(runs) == 2
            assert all(r.covered_from is None and r.covered_to is None for r in runs)
        export = client.get("/v1/me/export", headers=headers)
        assert export.status_code == 200
        document = json.loads(export.content)
        assert document["sync_inbox_resolutions"] is None
        assert document["sync_source_records"] is None


def test_flag_on_then_off_keeps_rows_and_hides_routes(world_of: Any) -> None:
    world = world_of("misgrade")
    (exception,) = world.inbox()["exceptions"]
    resolution = world.act(exception["id"], "dismiss")
    world.flag(False)
    assert world.client.get("/v1/sync/inbox", headers=world.headers).status_code == 404
    path = f"/v1/sync/inbox/resolutions/{resolution['id']}/revert"
    assert world.client.post(path, headers=world.headers).status_code == 404
    document = json.loads(world.client.get("/v1/me/export", headers=world.headers).content)
    assert [r["id"] for r in document["sync_inbox_resolutions"]] == [resolution["id"]]
    assert len(document["sync_source_records"]) == 3
    assert {r["external_bet_id"] for r in document["sync_source_records"]} == {
        "fx-grade-0001",
        "fx-grade-0002",
        "fx-grade-0003",
    }


def test_export_and_delete_carry_inbox_rows_with_the_check_my_bet_counter(
    world_of: Any,
) -> None:
    """Integration with F01: one account's export carries F01's ``entitlement_uses`` and
    both inbox members together, and deleting the account deletes all three kinds of row."""
    world = world_of("misgrade")
    (exception,) = world.inbox()["exceptions"]
    resolution = world.act(exception["id"], "dismiss")
    user_id = world.client.get("/v1/me", headers=world.headers).json()["id"]
    feature, day = "check_my_bet.checks_per_day", datetime(2026, 3, 14, tzinfo=UTC)
    with world.app.state.session_factory() as db:
        assert uses.take(db, user_id, feature, 5, day) is True
        db.commit()
    document = json.loads(world.client.get("/v1/me/export", headers=world.headers).content)
    assert [(u["feature"], u["used"]) for u in document["entitlement_uses"]] == [(feature, 1)]
    assert [r["id"] for r in document["sync_inbox_resolutions"]] == [resolution["id"]]
    assert len(document["sync_source_records"]) == 3

    assert world.client.delete("/v1/me", headers=world.headers).status_code == 204
    with world.app.state.session_factory() as db:
        for model in (EntitlementUse, SyncInboxResolution, SyncSourceRecord):
            assert db.scalars(select(model).where(model.user_id == user_id)).all() == [], model


def test_entitlement_free_tier_allowed_and_visitor_401(world_of: Any) -> None:
    world = world_of("misgrade")
    world.flag(True, "premium_gating")
    assert world.client.get("/v1/sync/inbox", headers=world.headers).status_code == 200
    assert world.client.get("/v1/sync/inbox").status_code == 401
    document = world.client.get("/v1/me/entitlements", headers=world.headers).json()
    assert document["features"]["sync_inbox"]["enabled"] is True


INBOX_ROUTES = (
    ("get", "/v1/sync/inbox"),
    ("post", f"/v1/sync/inbox/exceptions/grading_{'0' * 32}/correct"),
    ("post", f"/v1/sync/inbox/exceptions/grading_{'0' * 32}/dismiss"),
    ("get", "/v1/sync/inbox/resolutions"),
    ("post", f"/v1/sync/inbox/resolutions/{'0' * 32}/revert"),
)


def test_flag_on_visitor_and_suspended_account_are_refused_on_every_route(
    world_of: Any,
) -> None:
    world = world_of("misgrade")
    for method, path in INBOX_ROUTES:
        response = world.client.request(method, path)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "not_authenticated", path
    with world.app.state.session_factory() as db:
        db.execute(update(User).values(status="suspended"))
        db.commit()
    for method, path in INBOX_ROUTES:
        response = world.client.request(method, path, headers=world.headers)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "account_suspended", path
    with world.app.state.session_factory() as db:
        assert db.scalars(select(SyncInboxResolution)).all() == []


def test_dismiss_hides_and_revert_restores(world_of: Any) -> None:
    world = world_of("combined")
    inbox = world.inbox()
    for exception in inbox["exceptions"]:
        resolution = world.act(exception["id"], "dismiss")
        assert resolution["action"] == "dismiss" and resolution["change"] is None
    assert world.inbox()["exceptions"] == []
    assert world.inbox()["counts"] == {"gap": 0, "duplicate": 0, "grading": 0}
    assert len(_audit(world, "inbox.dismiss")) == 3
    history = world.client.get("/v1/sync/inbox/resolutions", headers=world.headers).json()
    assert history["total"] == 3 and len(history["items"]) == 3
    for item in history["items"]:
        world.revert(item["id"])
    assert world.inbox()["exceptions"] == inbox["exceptions"]


def test_a_dismissed_grading_exception_returns_when_either_side_changes(world_of: Any) -> None:
    world = world_of("misgrade")
    (exception,) = world.inbox()["exceptions"]
    world.act(exception["id"], "dismiss")
    assert world.inbox()["exceptions"] == []
    world.settle("fx-grade-0001", {"result": "push", "settled_at": "2026-01-12T00:00:00Z"})
    (again,) = world.inbox()["exceptions"]
    assert again["id"] != exception["id"]
    assert again["oddvex"]["summary"] == "Your OddVex record says push, payout $25.00."


def test_corrections_scenario_raises_one_exception_per_disagreement(world_of: Any) -> None:
    world = world_of("corrections")
    inbox = world.inbox()
    assert inbox["counts"] == {"gap": 0, "duplicate": 0, "grading": 7}
    assert _signature(world, inbox) == [("grading", (f"fx-fix-000{n}",), None) for n in range(1, 8)]
    # Same result, payout two cents apart: one exception. One cent apart: none.
    seven = by_kind(inbox, "grading")[6]
    assert seven["source"]["summary"] == "The source recorded this bet as won, payout $100.02."
    assert seven["oddvex"]["summary"] == "Your OddVex record says won, payout $100.00."


def test_correction_through_settle_when_the_source_sent_no_amount(world_of: Any) -> None:
    world = world_of("corrections")
    world.flag(True, "calculation_provenance")
    bet_id = world.bet_id("fx-fix-0001")
    target = next(e for e in world.inbox()["exceptions"] if oddvex_bet_ids(e) == [bet_id])
    assert target["source"]["summary"] == "The source recorded this bet as won, with no amount."
    assert target["correction_text"] == (
        "Record this bet as the source did: won. OddVex works out the payout from the "
        "stake and price. You can undo this."
    )
    resolution = world.act(target["id"], "correct")
    bet = world.bet(bet_id)
    assert (bet["result"], bet["payout"], bet["profit"]) == ("won", 79.5, 49.5)
    assert bet["settled_at"] == "2026-01-15T05:00:00Z"
    with world.app.state.session_factory() as db:
        row = db.scalar(select(Bet).where(Bet.id == bet_id).options(undefer(Bet.settle_record)))
        assert row is not None and row.settle_record is not None
        assert row.settle_record["method"] == "tracker.settle_single"
        assert settle_record_holds(row, row.settle_record)
    world.revert(resolution["id"])
    assert world.bet(bet_id)["result"] == "lost"


@pytest.mark.parametrize(
    ("external", "reason"),
    [
        ("fx-fix-0002", "The source's leg results do not give its bet result."),
        ("fx-fix-0004", "The source gave no amount and no result for every leg."),
        ("fx-fix-0005", "The source records a different stake."),
        ("fx-fix-0006", "The source records a different number of legs."),
    ],
)
def test_correction_refused_changes_nothing(world_of: Any, external: str, reason: str) -> None:
    world = world_of("corrections")
    bet_id = world.bet_id(external)
    target = next(e for e in world.inbox()["exceptions"] if oddvex_bet_ids(e) == [bet_id])
    before = _rows(world, bet_id)
    response = world.act(target["id"], "correct", status=409)
    assert response["error"]["code"] == "cannot_correct"
    assert response["error"]["message"].startswith(reason)
    assert _rows(world, bet_id) == before
    assert _resolutions(world) == [] and _audit(world, "inbox.correct") == []


def test_parlay_with_an_amount_and_no_leg_results_keeps_its_legs(world_of: Any) -> None:
    world = world_of("corrections")
    bet_id = world.bet_id("fx-fix-0003")
    target = next(e for e in world.inbox()["exceptions"] if oddvex_bet_ids(e) == [bet_id])
    world.act(target["id"], "correct")
    bet = world.bet(bet_id)
    assert (bet["status"], bet["result"], bet["payout"]) == ("settled", "won", 45.1)
    assert [leg["result"] for leg in bet["legs"]] == [None, None]


def test_gaps_cannot_be_checked_after_an_import_that_recorded_no_dates(
    make_settings: SettingsFactory,
) -> None:
    pages = [
        {"coverage": ["2026-01-05", "2026-01-24"], "bets": []},
        {"coverage": ["2026-01-25", "2026-02-14"], "bets": []},
        {"coverage": ["2026-02-15", "2026-02-28"], "bets": []},
    ]
    for world in build_world(make_settings, pages):
        world.sync()
        world.flag(False)
        world.sync()  # imported, but its dates are not recorded
        world.flag(True)
        world.sync()
        inbox = world.inbox()
        assert inbox["counts"]["gap"] == 0
        (account,) = inbox["accounts"]
        assert account["coverage_state"] == "partial"
        with world.app.state.session_factory() as db:
            unrecorded = db.scalars(
                select(SyncImportRun.started_at).where(SyncImportRun.covered_from.is_(None))
            ).one()
        # The day after the unrecorded import: it could have brought in any day up to then.
        assert account["unchecked_until"] == (unrecorded.date() + timedelta(days=1)).isoformat()
        assert account["imports_succeeded"] == 3
        # The two recorded imports; the hole between them is not shown as a gap.
        assert account["coverage"] == [
            {"from_date": "2026-02-15", "to_date": "2026-02-28"},
            {"from_date": "2026-01-05", "to_date": "2026-01-24"},
        ]
        assert "cannot be checked" in account["coverage_note"]


def test_an_import_that_left_bets_out_records_no_coverage(
    make_settings: SettingsFactory,
) -> None:
    scenario = SCENARIOS["misgrade"]
    for world in build_world(make_settings, scenario["pages"], max_bets_per_user=2):
        run = world.sync()
        assert run["imported_count"] == 2 and run["error_message"]
        with world.app.state.session_factory() as db:
            (row,) = db.scalars(select(SyncImportRun)).all()
            assert row.covered_from is None and row.covered_to is None
        (account,) = world.inbox()["accounts"]
        assert account["coverage"] == [] and account["coverage_state"] == "none"


def test_a_provider_that_reports_no_dates_is_never_checked_for_gaps(
    make_settings: SettingsFactory,
) -> None:
    scenario = SCENARIOS["gap"]
    for world in build_world(make_settings, scenario["pages"], coverage=False):
        world.replay(scenario["steps"])
        inbox = world.inbox()
        assert inbox["counts"]["gap"] == 0
        (account,) = inbox["accounts"]
        assert account["coverage_state"] == "none" and account["coverage"] == []


def test_source_record_takes_the_first_of_two_copies_in_one_fetch(
    make_settings: SettingsFactory,
) -> None:
    first = SCENARIOS["misgrade"]["pages"][1]["bets"][0]
    second = {**first, "result": "lost", "payout": "0.00"}
    pages = [{"coverage": ["2026-01-05", "2026-01-24"], "bets": [first, second]}]
    for world in build_world(make_settings, pages):
        world.sync()
        with world.app.state.session_factory() as db:
            (record,) = db.scalars(select(SyncSourceRecord)).all()
            assert (record.result, Decimal(record.payout or 0)) == ("won", Decimal("47.73"))
        assert world.inbox()["exceptions"] == []


def test_duplicate_source_side_without_a_stored_record(make_settings: SettingsFactory) -> None:
    scenario = SCENARIOS["duplicate"]
    for world in build_world(make_settings, scenario["pages"], flag_on=False):
        world.replay(scenario["steps"])
        world.flag(True)
        (dup,) = world.inbox()["exceptions"]
        assert dup["source"]["bets"] == [] and dup["source"]["as_of"] is None
        assert dup["source"]["summary"] == (
            "OddVex holds no copy of what the source sent for this bet."
        )


def test_a_disconnected_account_keeps_its_exceptions(world_of: Any) -> None:
    world = world_of("misgrade")
    response = world.client.delete(
        f"/v1/sync/connections/{world.connection_id}", headers=world.headers
    )
    assert response.status_code == 200
    inbox = world.inbox()
    assert inbox["accounts"] == []
    (grading,) = inbox["exceptions"]
    assert grading["connection_id"] is None
    assert grading["connection_label"] == "Disconnected account"
    world.act(grading["id"], "correct")
    assert world.inbox()["exceptions"] == []


def test_an_action_on_a_changed_exception_is_refused(world_of: Any) -> None:
    world = world_of("misgrade")
    (exception,) = world.inbox()["exceptions"]
    world.settle("fx-grade-0001", {"result": "push", "settled_at": "2026-01-12T00:00:00Z"})
    response = world.act(exception["id"], "correct", status=409)
    assert response["error"]["code"] == "exception_changed"
    assert world.act(exception["id"], "dismiss", status=409)["error"]["code"] == (
        "exception_changed"
    )


def test_gap_offers_only_dismiss_and_ids_are_validated(world_of: Any) -> None:
    world = world_of("gap")
    (gap,) = world.inbox()["exceptions"]
    response = world.act(gap["id"], "correct", status=409)
    assert response["error"]["code"] == "cannot_correct"
    for bad in ("gap_123", "other_" + "0" * 32, "gap_" + "G" * 32):
        world.act(bad, "dismiss", status=422)


def test_resolutions_belong_to_their_owner(world_of: Any) -> None:
    world = world_of("misgrade")
    (exception,) = world.inbox()["exceptions"]
    resolution = world.act(exception["id"], "dismiss")
    other = auth_headers(world.client, "grace@example.test")
    path = f"/v1/sync/inbox/resolutions/{resolution['id']}/revert"
    assert world.client.post(path, headers=other).status_code == 404
    assert world.client.get("/v1/sync/inbox/resolutions", headers=other).json()["total"] == 0
    assert (
        world.client.post(
            f"/v1/sync/inbox/exceptions/{exception['id']}/correct", headers=other
        ).status_code
        == 409
    )


def test_history_cap_makes_room_from_undone_entries_then_refuses(
    world_of: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = world_of("corrections")
    monkeypatch.setattr(limits, "MAX_INBOX_RESOLUTIONS", 3)
    exceptions = world.inbox()["exceptions"]
    done = [world.act(exception["id"], "dismiss") for exception in exceptions[:3]]
    # Full, but one entry is undone: the oldest undone entry makes room.
    world.revert(done[1]["id"])
    world.act(exceptions[3]["id"], "dismiss")
    history = world.client.get("/v1/sync/inbox/resolutions", headers=world.headers).json()
    assert history["total"] == 3
    assert done[1]["id"] not in {item["id"] for item in history["items"]}
    assert len(_audit(world, "inbox.revert")) == 1  # its audit entries stay
    # Full, and every entry still in force: refused.
    response = world.act(exceptions[4]["id"], "dismiss", status=409)
    assert response["error"]["code"] == "inbox_history_full"


def test_live_duplicate_restores_are_capped(world_of: Any) -> None:
    world = world_of("duplicate")
    with world.app.state.session_factory() as db:
        db.add_all(
            SyncInboxResolution(
                user_id=db.scalar(select(Bet.user_id).limit(1)),
                exception_id=f"duplicate_{n:032x}",
                kind="duplicate",
                action="correct",
                shown={},
                restore="{}",
                created_at=datetime(2026, 3, 1, tzinfo=UTC),
            )
            for n in range(3)
        )
        db.commit()
    world.app.state.settings.max_bets_per_user = 3
    (exception,) = world.inbox()["exceptions"]
    response = world.act(exception["id"], "correct", status=409)
    assert response["error"]["code"] == "inbox_restore_full"


def test_duplicate_revert_respects_the_bet_cap(world_of: Any) -> None:
    world = world_of("duplicate")
    (exception,) = world.inbox()["exceptions"]
    resolution = world.act(exception["id"], "correct")
    world.add_manual({**SCENARIOS["duplicate"]["steps"][1]["manual"], "ref": "refill"})
    world.app.state.settings.max_bets_per_user = len(world.bets())
    response = world.revert(resolution["id"], status=409)
    assert response["error"]["code"] == "bet_limit_reached"


def test_paging_and_kind_filter(world_of: Any) -> None:
    world = world_of("corrections")
    full = world.inbox()
    pages = [world.inbox(limit=3, offset=offset)["exceptions"] for offset in (0, 3, 6)]
    assert [e["id"] for page in pages for e in page] == [e["id"] for e in full["exceptions"]]
    assert world.inbox(limit=3, offset=6)["total"] == 7
    assert world.inbox(offset=500)["exceptions"] == []
    filtered = world.inbox(kind="gap")
    assert filtered["total"] == 0 and filtered["counts"]["grading"] == 7
    # Every exception an account can have can be paged to (gaps, duplicates and grading
    # together can pass 10,000).
    assert world.inbox(offset=100_000)["exceptions"] == []
    for params in ({"limit": 0}, {"limit": 201}, {"offset": 100_001}, {"kind": "other"}):
        response = world.client.get("/v1/sync/inbox", params=params, headers=world.headers)
        assert response.status_code == 422, params


# ===================================================================== pure detector
T0 = datetime(2026, 2, 3, 18, 0, tzinfo=UTC)


def _bet(bet_id: str, source: str, placed: datetime, **kw: Any) -> BetRow:
    values: dict[str, Any] = {
        "id": bet_id,
        "source": source,
        "connection_id": "c" * 32 if source == "sync" else None,
        "sportsbook_key": "lanternfish",
        "stake": Decimal("25.00"),
        "odds_decimal": Decimal("1.740741"),
        "placed_at": placed,
        "status": "pending",
        "result": None,
        "payout": None,
        "leg_count": 1,
    }
    values.update(kw)
    return BetRow(**values)


def _snapshot(bets: list[BetRow], sources: list[SourceRow] = (), **kw: Any) -> LedgerSnapshot:  # type: ignore[assignment]
    """``markets`` (bet id -> market names) gives each bet legs with only a market;
    ``legs`` (bet id -> ``LegKey`` tuple) gives them in full."""
    markets = kw.get("markets", {b.id: ("moneyline",) for b in bets})
    legs = {bet_id: tuple(sorted(LegKey(m) for m in names)) for bet_id, names in markets.items()}
    legs.update(kw.get("legs", {}))
    return LedgerSnapshot(
        bets=tuple(bets),
        legs=legs,
        sources={s.bet_id: s for s in sources},
        connections=kw.get("connections", ()),
        dismissed=frozenset(kw.get("dismissed", ())),
    )


def _source(bet_id: str, result: str, payout: str | None) -> SourceRow:
    return SourceRow(
        bet_id=bet_id,
        status="settled",
        result=result,
        stake=Decimal("25.00"),
        payout=Decimal(payout) if payout is not None else None,
        seen_at=T0,
    )


def test_duplicate_window_is_48_hours_inclusive() -> None:
    synced = _bet("s" * 32, "sync", T0)
    at_edge = _bet("m" * 32, "manual", T0 + timedelta(hours=48))
    past_edge = _bet("n" * 32, "manual", T0 + timedelta(hours=48, seconds=1))
    assert [e.kind for e in detect.detect(_snapshot([synced, at_edge]))] == ["duplicate"]
    assert detect.detect(_snapshot([synced, past_edge])) == []
    before = _bet("p" * 32, "manual", T0 - timedelta(hours=48))
    assert [e.bet_ids for e in detect.detect(_snapshot([synced, before]))] == [("s" * 32, "p" * 32)]


def test_payout_tolerance_is_one_cent() -> None:
    odd = _bet("s" * 32, "sync", T0, status="settled", result="won", payout=Decimal("43.52"))
    within = detect.detect(_snapshot([odd], [_source("s" * 32, "won", "43.53")]))
    beyond = detect.detect(_snapshot([odd], [_source("s" * 32, "won", "43.54")]))
    assert within == [] and [e.kind for e in beyond] == ["grading"]
    no_amount = detect.detect(_snapshot([odd], [_source("s" * 32, "won", None)]))
    assert no_amount == []
    pending = _bet("s" * 32, "sync", T0)
    assert [
        e.kind for e in detect.detect(_snapshot([pending], [_source("s" * 32, "won", None)]))
    ] == ["grading"]


def test_a_source_still_pending_raises_nothing() -> None:
    odd = _bet("s" * 32, "sync", T0, status="settled", result="lost", payout=Decimal("0.00"))
    source = SourceRow(
        bet_id="s" * 32,
        status="pending",
        result=None,
        stake=Decimal("25.00"),
        payout=None,
        seen_at=T0,
    )
    assert detect.detect(_snapshot([odd], [source])) == []


def test_detect_is_pure_and_order_independent() -> None:
    bets = [_bet(f"s{n:031d}", "sync", T0 + timedelta(hours=n)) for n in range(4)] + [
        _bet(f"m{n:031d}", "manual", T0 + timedelta(hours=n, minutes=30)) for n in range(4)
    ]
    connections = (
        ConnectionRow(
            id="c" * 32,
            intervals=((date(2026, 1, 1), date(2026, 1, 3)), (date(2026, 1, 6), date(2026, 1, 9))),
            unchecked_until=None,
        ),
    )
    sources = [_source(f"s{n:031d}", "won", "43.52") for n in range(2)]
    forward = _snapshot(bets, sources, connections=connections)
    backward = _snapshot(list(reversed(bets)), list(reversed(sources)), connections=connections)
    first = detect.detect(forward)
    assert first == detect.detect(forward) == detect.detect(backward)
    assert [e.kind for e in first] == ["gap"] + ["duplicate"] * 4 + ["grading"] * 2
    assert first[0].dates == (date(2026, 1, 4), date(2026, 1, 5))
    # Greedy one-to-one: each synced bet takes the nearest hand-entered one.
    assert [e.bet_ids for e in first[1:5]] == [(f"s{n:031d}", f"m{n:031d}") for n in range(4)]


def test_gap_holes_up_to_an_unrecorded_import_are_not_reported() -> None:
    intervals = (
        (date(2026, 1, 1), date(2026, 1, 3)),
        (date(2026, 1, 10), date(2026, 1, 12)),
        (date(2026, 1, 20), date(2026, 1, 22)),
    )
    connection = ConnectionRow(id="c" * 32, intervals=intervals, unchecked_until=date(2026, 1, 15))
    (gap,) = detect.detect(_snapshot([], connections=(connection,)))
    assert gap.dates == (date(2026, 1, 16), date(2026, 1, 19))


def test_kinds_registry_matches_schema() -> None:
    import typing

    assert set(corrections.KINDS) == set(typing.get_args(InboxKind)) == set(detect.DETECTORS)
    assert corrections.KINDS["gap"].actions == ("dismiss",)
    assert corrections.KINDS["duplicate"].actions == ("correct", "dismiss")
    assert corrections.KINDS["grading"].actions == ("correct", "dismiss")


def test_exception_ids_do_not_depend_on_the_numeric_scale() -> None:
    odd = _bet("s" * 32, "sync", T0, status="settled", result="lost", payout=Decimal("0"))
    odd_scaled = _bet(
        "s" * 32, "sync", T0, status="settled", result="lost", payout=Decimal("0.0000000000")
    )
    source = _source("s" * 32, "won", "47.73")
    assert (
        detect.detect(_snapshot([odd], [source]))[0].id
        == detect.detect(_snapshot([odd_scaled], [source]))[0].id
    )


def test_disconnect_with_data_removes_source_records(world_of: Any) -> None:
    world = world_of("misgrade")
    response = world.client.delete(
        f"/v1/sync/connections/{world.connection_id}",
        params={"delete_data": "true"},
        headers=world.headers,
    )
    assert response.status_code == 200
    with world.app.state.session_factory() as db:
        assert db.scalars(select(SyncSourceRecord)).all() == []
    assert world.inbox()["exceptions"] == []


def test_mock_import_records_its_dates(make_app: AppFactory) -> None:
    app = make_app()
    with TestClient(app) as client:
        enable(app)
        headers = auth_headers(client)
        connection = client.post(
            "/v1/sync/connections", json={"provider": "mock"}, headers=headers
        ).json()
        client.post(f"/v1/sync/connections/{connection['id']}/sync", headers=headers)
        client.post(f"/v1/sync/connections/{connection['id']}/sync", headers=headers)
        inbox = client.get("/v1/sync/inbox", headers=headers).json()
        assert inbox["exceptions"] == []
        (account,) = inbox["accounts"]
        assert account["coverage_state"] == "checked" and len(account["coverage"]) == 1
        with app.state.session_factory() as db:
            assert len(db.scalars(select(SyncSourceRecord)).all()) == 12
            db.execute(update(SyncImportRun).values(covered_from=None))
            db.commit()
        assert (
            client.get("/v1/sync/inbox", headers=headers).json()["accounts"][0]["coverage_state"]
            == "none"
        )


def _brute_force_pairs(snapshot: LedgerSnapshot) -> list[tuple[str, str]]:
    """The duplicate rule written as plainly as possible, to check the faster matcher."""
    synced = sorted(
        (b for b in snapshot.bets if b.source == "sync"), key=lambda b: (b.placed_at, b.id)
    )
    manual = [b for b in snapshot.bets if b.source == "manual"]
    used: set[str] = set()
    pairs = []

    def markets(bet_id: str) -> list[str] | None:
        legs = snapshot.legs.get(bet_id)
        return sorted(leg.market for leg in legs) if legs is not None else None

    for s in synced:
        if markets(s.id) is None:
            continue
        # The nearest unmatched hand-entered bets with the same book, stake, price, leg
        # count and markets, within the window; at most the probe cap of them is looked at.
        options = sorted(
            (abs(s.placed_at - m.placed_at), m.placed_at, m.id)
            for m in manual
            if m.id not in used
            and (m.sportsbook_key, m.stake, m.odds_decimal, m.leg_count)
            == (s.sportsbook_key, s.stake, s.odds_decimal, s.leg_count)
            and markets(m.id) == markets(s.id)
            and abs(s.placed_at - m.placed_at) <= limits.DUPLICATE_WINDOW
        )[: limits.MAX_DUPLICATE_PROBES]
        for _, _, m_id in options:
            if (
                detect.legs_agree(snapshot.legs[s.id], snapshot.legs[m_id])
                and detect.exception_id("duplicate", f"duplicate|{s.id}|{m_id}")
                not in snapshot.dismissed
            ):
                used.add(m_id)
                pairs.append((s.id, m_id))
                break
    return pairs


def test_duplicate_matching_agrees_with_the_plain_rule() -> None:
    import random

    rng = random.Random(20260303)
    for _ in range(200):
        bets = []
        for n in range(rng.randint(1, 14)):
            # Coarse times and few stakes, so ties, shared instants and the window edge occur.
            placed = T0 + timedelta(hours=12 * rng.randint(-6, 6))
            bets.append(
                _bet(
                    f"{n:02d}" + "a" * 30,
                    rng.choice(["sync", "manual"]),
                    placed,
                    stake=Decimal(rng.choice(["25.00", "30.00"])),
                )
            )
        markets = {b.id: (rng.choice(["moneyline", "spread"]),) for b in bets}
        snapshot = _snapshot(bets, markets=markets)
        found = [e.bet_ids for e in detect.detect(snapshot) if e.kind == "duplicate"]
        assert sorted(found) == sorted(_brute_force_pairs(snapshot))


# ================================================================ round 1 regressions
def test_a_bet_in_another_league_and_event_is_not_a_duplicate(
    make_settings: SettingsFactory,
) -> None:
    """Same book, stake, price and market, 18 hours apart, but another league, event and
    selection: not reported, and nothing can be removed."""
    pages = SCENARIOS["duplicate"]["pages"]
    for world in build_world(make_settings, [pages[0]]):
        world.sync()
        world.add_manual(
            {
                "ref": "soccer",
                "bet_type": "straight",
                "stake": 25.0,
                "sportsbook": "Lanternfish Sportsbook (synthetic)",
                "placed_at": "2026-02-04T12:00:00Z",
                "legs": [
                    {
                        "selection": "Brightwater Rovers ML",
                        "market": "moneyline",
                        "league": "soccer",
                        "event_label": "Brightwater Rovers at Aldermoor Athletic",
                        "odds": -135,
                    }
                ],
            }
        )
        inbox = world.inbox()
        assert inbox["counts"]["duplicate"] == 0 and by_kind(inbox, "duplicate") == []


def test_two_hand_entered_copies_of_one_imported_bet_raise_one_duplicate(
    world_of: Any,
) -> None:
    world = world_of("duplicate")
    copy = SCENARIOS["duplicate"]["steps"][1]["manual"]
    world.add_manual({**copy, "ref": "hand-dup-second", "placed_at": "2026-02-03T21:00:00Z"})
    inbox = world.inbox()
    assert inbox["counts"]["duplicate"] == 1
    (dup,) = by_kind(inbox, "duplicate")
    # The nearest copy (two hours after, not three).
    assert oddvex_bet_ids(dup) == [world.bet_id("fx-dup-0001"), world.manual["hand-dup-copy"]]


def test_two_imported_bets_and_one_hand_entered_copy_raise_one_duplicate(
    make_settings: SettingsFactory,
) -> None:
    """One to one through the API: a hand-entered bet is matched to one imported bet only,
    even when the account imported two with the same details."""
    page = SCENARIOS["duplicate"]["pages"][0]
    twin = {**page["bets"][0], "id": "fx-dup-0002", "placed_at": "2026-02-03T19:00:00Z"}
    pages = [{**page, "bets": [page["bets"][0], twin]}]
    for world in build_world(make_settings, pages):
        world.sync()
        world.add_manual(SCENARIOS["duplicate"]["steps"][1]["manual"])
        inbox = world.inbox()
        assert inbox["counts"]["duplicate"] == 1
        (dup,) = by_kind(inbox, "duplicate")
        # The older imported bet takes the copy first.
        assert oddvex_bet_ids(dup) == [world.bet_id("fx-dup-0001"), world.manual["hand-dup-copy"]]


def test_duplicate_sentences_say_what_was_compared(world_of: Any) -> None:
    world = world_of("duplicate")
    (dup,) = world.inbox()["exceptions"]
    assert dup["source"]["summary"] == "The source sent the imported bet shown here."
    assert dup["oddvex"]["summary"] == (
        "These look like the same bet: the imported one and one you entered by hand have "
        "the same book, stake, price and markets, no league or event that differs, and "
        "were placed within 48 hours of each other."
    )
    assert dup["correction_text"] == (
        "If they are the same bet, remove the one you entered by hand. The imported bet "
        "stays. You can undo this."
    )
    for text in (dup["source"]["summary"], dup["oddvex"]["summary"]):
        assert "twice" not in text and "once" not in text


def _legs(*legs: tuple[str, str, str, str]) -> tuple[LegKey, ...]:
    """Legs from ``(market, league, event_id, event_label)``."""
    return tuple(
        sorted(
            LegKey(fold(market), fold(league), digest(event_id), digest(label))
            for market, league, event_id, label in legs
        )
    )


def test_legs_agree_only_where_both_legs_say() -> None:
    ml = ("moneyline", "nba", "", "Ironvale Anvils at Harbor City Tides")
    assert detect.legs_agree(
        _legs(ml), _legs(("moneyline", "NBA", "", "ironvale anvils  AT harbor city tides"))
    )
    assert detect.legs_agree(_legs(ml), _legs(("moneyline", "", "", "")))  # nothing to differ
    assert not detect.legs_agree(_legs(ml), _legs(("moneyline", "soccer", "", "")))
    assert not detect.legs_agree(_legs(ml), _legs(("moneyline", "nba", "", "Other at Harbor City")))
    assert not detect.legs_agree(_legs(ml), _legs(("spread", "nba", "", "")))
    # The event id decides when both legs have one, whatever the labels say.
    assert detect.legs_agree(
        _legs(("moneyline", "nba", "ev1", "A at B")), _legs(("moneyline", "nba", "ev1", "B vs A"))
    )
    assert not detect.legs_agree(
        _legs(("moneyline", "nba", "ev1", "A at B")), _legs(("moneyline", "nba", "ev2", "A at B"))
    )
    assert detect.legs_agree(
        _legs(("moneyline", "nba", "ev1", "A at B")), _legs(("moneyline", "nba", "", "A at B"))
    )
    # Line and outcome, where both have one.
    assert not detect.legs_agree(
        (LegKey("spread", line="-1.50"),), (LegKey("spread", line="-2.50"),)
    )
    assert detect.legs_agree((LegKey("spread", line="-1.50"),), (LegKey("spread"),))
    assert not detect.legs_agree(
        (LegKey("moneyline", outcome="home"),), (LegKey("moneyline", outcome="away"),)
    )


def test_parlay_legs_are_paired_one_to_one() -> None:
    e1, e2 = "A at B", "C at D"
    # Side by side the second pair differs, but crossing the pairs agrees.
    a = _legs(("moneyline", "", "", ""), ("moneyline", "nba", "", e1))
    b = _legs(("moneyline", "nba", "", ""), ("moneyline", "nba", "", e2))
    assert detect.legs_agree(a, b)
    # Two legs of the same event cannot both pair with one leg.
    assert not detect.legs_agree(
        _legs(("moneyline", "nba", "", e1), ("moneyline", "nba", "", e1)),
        _legs(("moneyline", "nba", "", e1), ("moneyline", "nba", "", e2)),
    )


def test_duplicate_probes_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    synced = _bet("s" * 32, "sync", T0)
    near = [_bet(f"m{n:031d}", "manual", T0 + timedelta(minutes=n + 1)) for n in range(4)]
    far = _bet("z" * 32, "manual", T0 + timedelta(hours=10))
    other = (LegKey("moneyline", "soccer"),)
    legs = {b.id: other for b in near} | {synced.id: (LegKey("moneyline", "nba"),)}
    snapshot = _snapshot([synced, *near, far], legs=legs)
    monkeypatch.setattr(limits, "MAX_DUPLICATE_PROBES", 4)
    assert detect.detect(snapshot) == []  # the four nearest disagree; the fifth is not looked at
    monkeypatch.setattr(limits, "MAX_DUPLICATE_PROBES", 5)
    assert [e.bet_ids for e in detect.detect(snapshot)] == [(synced.id, far.id)]


def test_duplicate_matching_with_legs_agrees_with_the_plain_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import random

    monkeypatch.setattr(limits, "MAX_DUPLICATE_PROBES", 3)
    rng = random.Random(20261203)
    for _ in range(200):
        bets = [
            _bet(
                f"{n:02d}" + "b" * 30,
                rng.choice(["sync", "manual"]),
                T0 + timedelta(hours=12 * rng.randint(-6, 6)),
            )
            for n in range(rng.randint(1, 16))
        ]
        legs = {
            b.id: (
                LegKey(
                    "moneyline",
                    rng.choice(["", "nba", "nhl"]),
                    b"",
                    digest(rng.choice(["", "A at B", "C at D"])),
                ),
            )
            for b in bets
        }
        snapshot = _snapshot(bets, legs=legs)
        found = [e.bet_ids for e in detect.detect(snapshot) if e.kind == "duplicate"]
        assert sorted(found) == sorted(_brute_force_pairs(snapshot))


def test_nothing_found_never_claims_a_match_it_did_not_compare(
    make_settings: SettingsFactory,
) -> None:
    """Bets imported while the inbox was off have no copy of what the source sent: the
    inbox says it could compare none of them, and compares them after the next import."""
    settled_page = SCENARIOS["misgrade"]["pages"][1]
    for world in build_world(make_settings, [settled_page], flag_on=False):
        world.sync()
        imported = len(world.bets())
        world.settle("fx-grade-0001", {"result": "lost", "settled_at": "2026-01-11T09:00:00Z"})
        world.flag(True)
        inbox = world.inbox()
        assert inbox["exceptions"] == []
        assert (inbox["imported_bets"], inbox["compared_bets"]) == (imported, 0)
        assert inbox["accounts"][0]["compared_bets"] == 0
        assert inbox["awaiting_bets"] == imported
        assert inbox["summary"] == (
            f"The inbox compared none of your {imported} imported bets with what the source "
            f"sent. OddVex holds no copy of what the source sent for all {imported} of them "
            "(for example, bets imported while the inbox was off); they are compared if an "
            "import from their account brings them in again. Some dates could not be checked "
            "for gaps; each account says which."
        )
        assert inbox["accounts"][0]["comparison_note"] == (
            f"{imported} imported bets from this account, 0 compared with what the source "
            f"sent. OddVex holds no copy of what the source sent for all {imported} of them "
            "(for example, bets imported while the inbox was off); they are compared if an "
            "import from this account brings them in again."
        )
        assert "match" not in inbox["summary"]
        world.sync()
        after = world.inbox()
        assert after["counts"]["grading"] == 1
        assert (after["imported_bets"], after["compared_bets"]) == (imported, imported)
        assert after["accounts"][0]["compared_bets"] == imported
        assert after["awaiting_bets"] == 0


def test_summary_when_every_imported_bet_was_compared(world_of: Any) -> None:
    world = world_of("gap")
    world.sync()  # covers the hole
    inbox = world.inbox()
    assert inbox["exceptions"] == []
    assert inbox["summary"] == ("The inbox compared all 2 imported bets with what the source sent.")


def _one_bet_page(result: str | None) -> dict[str, Any]:
    """One straight bet, open at the source (``result=None``) or settled with ``result``."""
    page: dict[str, Any] = json.loads(json.dumps(SCENARIOS["duplicate"]["pages"][0]))
    bet = page["bets"][0]
    page["bets"] = [bet]
    settled = result is not None
    bet.update(
        id="fx-open-0001",
        result=result,
        payout="0.00" if settled else None,
        settled_at="2026-02-04T02:00:00Z" if settled else None,
    )
    bet["legs"][0]["result"] = result
    return page


def test_a_bet_the_source_has_not_settled_is_not_counted_as_compared(
    make_settings: SettingsFactory,
) -> None:
    """The rule compares only bets the source has settled. A bet the source still has
    open, settled by hand in OddVex, raises nothing, and the summary does not count it as
    compared: it says the source has no result yet."""
    for world in build_world(make_settings, [_one_bet_page(None), _one_bet_page("lost")]):
        world.sync()
        world.settle("fx-open-0001", {"result": "won", "settled_at": "2026-02-04T03:00:00Z"})
        inbox = world.inbox()
        assert inbox["exceptions"] == []
        assert (inbox["imported_bets"], inbox["compared_bets"]) == (1, 0)
        assert inbox["source_open_bets"] == 1
        (account,) = inbox["accounts"]
        assert (account["compared_bets"], account["source_open_bets"]) == (0, 1)
        assert inbox["summary"] == (
            "The inbox compared none of your 1 imported bet with what the source sent. It is "
            "still open at the source, so there is no result to compare yet; it is compared "
            "if an import from its account brings the source's result."
        )
        assert account["comparison_note"] == (
            "1 imported bet from this account, 0 compared with what the source sent. It is "
            "still open at the source, so there is no result to compare yet; it is compared "
            "if an import from this account brings the source's result."
        )
        # Once the source settles it, the next import compares it.
        world.sync()
        after = world.inbox()
        assert (after["compared_bets"], after["source_open_bets"]) == (1, 0)
        assert after["counts"]["grading"] == 1


def test_bets_kept_after_a_disconnect_are_never_promised_a_comparison(
    make_settings: SettingsFactory,
) -> None:
    """Imported while the inbox was off, kept on disconnect, the same provider connected
    again (how an expired link is renewed): no import relinks a kept bet, so the summary
    says they are not compared and promises nothing, before and after two imports."""
    settled_page = SCENARIOS["misgrade"]["pages"][1]
    for world in build_world(make_settings, [settled_page], flag_on=False):
        world.sync()
        imported = len(world.bets())
        response = world.client.delete(
            f"/v1/sync/connections/{world.connection_id}", headers=world.headers
        )
        assert response.status_code == 200, response.text
        world.flag(True)
        response = world.client.post(
            "/v1/sync/connections", json={"provider": "inbox_fixture"}, headers=world.headers
        )
        assert response.status_code == 201, response.text
        world.connection_id = response.json()["id"]
        expected = (
            f"The inbox compared none of your {imported} imported bets with what the source "
            f"sent. All {imported} of them were kept when their account was disconnected, so "
            "no import can bring what the source sent for them, and they are not compared."
        )
        for imports in range(3):
            inbox = world.inbox()
            assert "brings them in again" not in inbox["summary"]
            assert inbox["summary"].startswith(expected), imports
            assert (inbox["imported_bets"], inbox["compared_bets"]) == (imported, 0)
            assert (inbox["kept_bets"], inbox["awaiting_bets"]) == (imported, 0)
            (account,) = inbox["accounts"]
            assert account["compared_bets"] == 0
            assert account["comparison_note"] == (
                "OddVex holds no bets imported from this account."
            )
            world.sync()


def test_a_kept_bet_is_compared_with_a_copy_no_import_updates(world_of: Any) -> None:
    """A bet kept after a disconnect keeps the last copy the source sent; the summary says
    that copy can no longer be updated."""
    world = world_of("misgrade")
    response = world.client.delete(
        f"/v1/sync/connections/{world.connection_id}", headers=world.headers
    )
    assert response.status_code == 200
    inbox = world.inbox()
    assert inbox["summary"] == (
        "The inbox compared all 3 imported bets with what the source sent. All 3 of them "
        "were kept when their account was disconnected: they are compared with the last "
        "copy the source sent, which no import can update."
    )
    assert (inbox["imported_bets"], inbox["compared_bets"], inbox["kept_compared_bets"]) == (
        3,
        3,
        3,
    )


def test_coverage_is_checked_when_an_unrecorded_import_hides_no_gap(world_of: Any) -> None:
    world = world_of("gap")
    world.flag(False)
    world.sync()  # an import that records no dates
    with world.app.state.session_factory() as db:
        db.execute(
            update(SyncImportRun)
            .where(SyncImportRun.covered_from.is_(None))
            .values(started_at=datetime(2026, 1, 10, 12, tzinfo=UTC))
        )
        db.commit()
    world.flag(True)
    inbox = world.inbox()
    (account,) = inbox["accounts"]
    # The day after it (January 11) falls inside the first range: no gap is hidden.
    assert account["coverage_state"] == "checked" and account["unchecked_until"] is None
    assert account["coverage_note"] == (
        "Every gap between the dates below can be checked: the imports that did not record "
        "their dates ran before any gap could start."
    )
    assert inbox["counts"]["gap"] == 1


def test_inbox_copies_are_stored_as_compact_utf8(world_of: Any) -> None:
    from sqlalchemy import text

    world = world_of("misgrade")
    with world.app.state.session_factory() as db:
        db.add(
            SyncInboxResolution(
                user_id=db.scalar(select(Bet.user_id).limit(1)),
                exception_id="gap_" + "1" * 32,
                kind="gap",
                action="dismiss",
                shown={"title": "\U0001f40b Tides", "n": 1},
                change={"before": {"selection": "\u00e9clair"}, "after": None},
                created_at=datetime(2026, 3, 1, tzinfo=UTC),
            )
        )
        db.commit()
        shown, change = db.execute(text("SELECT shown, change FROM sync_inbox_resolutions")).one()
        assert shown == '{"title":"\U0001f40b Tides","n":1}'
        assert change == '{"before":{"selection":"\u00e9clair"},"after":null}'
        row = db.scalar(select(SyncInboxResolution))
        assert row is not None and row.shown == {"title": "\U0001f40b Tides", "n": 1}


def test_parlay_correction_clears_leg_results_the_source_did_not_send(
    make_settings: SettingsFactory,
) -> None:
    """A leg the user graded lost earlier cannot stay lost on a bet recorded as won."""
    pages = SCENARIOS["corrections"]["pages"]
    for world in build_world(make_settings, pages):
        world.sync()
        bet_id = world.bet_id("fx-fix-0003")
        legs = world.bet(bet_id)["legs"]
        world.settle(
            "fx-fix-0003",
            {
                "leg_results": [
                    {"leg_id": legs[0]["id"], "result": "lost"},
                    {"leg_id": legs[1]["id"], "result": "won"},
                ],
                "settled_at": "2026-01-16T06:00:00Z",
            },
        )
        world.sync()
        target = next(e for e in world.inbox()["exceptions"] if oddvex_bet_ids(e) == [bet_id])
        resolution = world.act(target["id"], "correct")
        bet = world.bet(bet_id)
        assert (bet["result"], bet["payout"]) == ("won", 45.1)
        assert [leg["result"] for leg in bet["legs"]] == [None, None]
        world.revert(resolution["id"])
        assert [leg["result"] for leg in world.bet(bet_id)["legs"]] == ["lost", "won"]


def test_an_import_records_only_its_own_connections_bets(make_app: AppFactory) -> None:
    """After a disconnect that keeps the bets, a new connection to the same account does
    not take over the kept bets' source records."""
    app = make_app()
    with TestClient(app) as client:
        enable(app)
        headers = auth_headers(client)
        first = client.post("/v1/sync/connections", json={"provider": "mock"}, headers=headers)
        first_id = first.json()["id"]
        for _ in range(2):
            client.post(f"/v1/sync/connections/{first_id}/sync", headers=headers)
        assert client.delete(f"/v1/sync/connections/{first_id}", headers=headers).status_code == 200
        second = client.post("/v1/sync/connections", json={"provider": "mock"}, headers=headers)
        client.post(f"/v1/sync/connections/{second.json()['id']}/sync", headers=headers)
        with app.state.session_factory() as db:
            records = db.scalars(select(SyncSourceRecord)).all()
            assert len(records) == 12
            assert {r.connection_id for r in records} == {first_id}


def test_one_inbox_read_per_user_at_a_time(make_settings: SettingsFactory) -> None:
    from oddvex_api.ratelimit import _in_progress

    scenario = SCENARIOS["misgrade"]
    for world in build_world(make_settings, scenario["pages"], rate_limit_enabled=True):
        world.replay(scenario["steps"])
        user_id = world.client.get("/v1/me", headers=world.headers).json()["id"]
        counter = _in_progress(world.app, "sync_inbox_read")
        assert counter.enter(user_id, 1)  # another read of this user is running
        response = world.client.get("/v1/sync/inbox", headers=world.headers)
        assert response.status_code == 429 and response.headers["retry-after"]
        counter.leave(user_id)
        assert world.client.get("/v1/sync/inbox", headers=world.headers).status_code == 200


def test_export_carries_each_runs_recorded_dates(world_of: Any) -> None:
    world = world_of("gap")
    document = json.loads(world.client.get("/v1/me/export", headers=world.headers).content)
    assert sorted((r["covered_from"], r["covered_to"]) for r in document["sync_runs"]) == [
        ("2026-01-05", "2026-01-24"),
        ("2026-01-29", "2026-02-14"),
    ]
