"""The three "Done when" lines of F15, Bet Tags & Source Scorecard (design note section 7).

* bulk rules apply to past bets and to newly synced bets;
* tags with fewer than 30 settled bets show "not enough data";
* tags survive CSV export and import.

Every account is synthetic (``data/fixtures/bet_tags/``); expected values are hand-worked in
``rules_expected.json``, ``results_expected.json`` and ``csv_expected.csv``.
"""

from __future__ import annotations

import ast
import random
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from oddvex_api.bettags import limits
from oddvex_api.bettags.rules import Subject, matches, subject_of, subjects_of_user
from oddvex_api.db import Bet, BetLeg
from oddvex_api.quant.tag_results import MIN_SETTLED_BETS

from .bet_tags_support import (
    FIXTURES,
    Account,
    account,
    build_csv_account,
    csv_rows,
    csv_sync_pages,
    fixture,
    make_tags_app,
    parts,
    set_flags,
    set_plan,
    with_refs,
)
from .provenance_support import frozen_service_clock
from .test_provenance_flag import _Statements

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"


# ------------------------------------------------------------------ helpers
def tagged(acct: Account, tag_name: str) -> dict[str, str]:
    """bet id -> via, for the bets carrying ``tag_name``."""
    tag_id = acct.tag_id(tag_name)
    return {
        bet_id: via
        for bet_id, links in acct.links().items()
        for linked, via in links
        if linked == tag_id
    }


def write_rules_account(acct: Account) -> dict[str, str]:
    """``rules_account.json``: 12 bets through the API, 4 through the synthetic sync
    provider (whose app serves ``synced`` as its one page). Returns bet id -> reference."""
    doc = fixture("rules_account.json")
    refs = {acct.create_bet(bet["create"])["id"]: bet["ref"] for bet in doc["bets"]}
    acct.sync(acct.connect("tags_fixture"))
    for bet in acct.bet_rows():
        if bet.external_bet_id:
            refs[bet.id] = bet.external_bet_id
    assert sorted(refs.values()) == sorted(
        [b["ref"] for b in doc["bets"]] + [b["id"] for b in doc["synced"]]
    )
    return refs


def create_rule(acct: Account, tag: str, conditions: dict[str, str], existing: bool) -> Any:
    body = {"tag_id": acct.tag_id(tag), "conditions": conditions, "apply_to_existing": existing}
    return acct.call("POST", "/v1/bet-tags/rules", 201, json=body)


# ------------------------------------------------- Done when 1: past bets
def test_bulk_rule_applies_to_past_bets(make_settings: Any) -> None:
    doc = fixture("rules_account.json")
    expected = fixture("rules_expected.json")["expected"]
    app = make_tags_app(make_settings, pages=[doc["synced"]])
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        acct = account(client)
        refs = write_rules_account(acct)
        for rule in doc["rules"]:
            acct.create_tag(rule["tag"])
        # Half the rules link at creation, half through the apply route.
        rule_ids = {}
        for n, rule in enumerate(doc["rules"]):
            created = create_rule(acct, rule["tag"], rule["conditions"], existing=n % 2 == 0)
            rule_ids[rule["tag"]] = created["rule"]["id"]
            if n % 2 == 0:
                assert created["applied"]["linked"] == len(expected[rule["tag"]])
            else:
                assert created["applied"] is None
                assert tagged(acct, rule["tag"]) == {}
                applied = acct.call("POST", f"/v1/bet-tags/rules/{created['rule']['id']}/apply")
                assert applied["linked"] == len(expected[rule["tag"]])
                assert applied["examined"] == len(refs)
        for tag, refs_expected in expected.items():
            found = tagged(acct, tag)
            assert sorted(refs[bet_id] for bet_id in found) == sorted(refs_expected), tag
            assert set(found.values()) == {"rule"}
        # Applying again links nothing new.
        for tag, rule_id in rule_ids.items():
            again = acct.call("POST", f"/v1/bet-tags/rules/{rule_id}/apply")
            assert again["linked"] == 0
            assert again["already_linked"] == len(expected[tag])


# ------------------------------------------ Done when 1: newly synced bets
def _mock_account_with_rules(
    client: TestClient, email: str = "ada@example.test"
) -> tuple[Account, str, set[str]]:
    """A premium account: first mock import (10 bets), then rule A (the mock book) and rule
    B (market ``TOTAL``), both with ``apply_to_existing: false``."""
    acct = account(client, email)
    connection = acct.connect("mock")
    with frozen_service_clock():
        acct.sync(connection)
    first = {bet.id for bet in acct.bet_rows()}
    assert len(first) == 10
    acct.create_tag("Mock book")
    acct.create_tag("Totals")
    create_rule(acct, "Mock book", {"sportsbook": "MOCKINGBIRD sportsbook (mock)"}, False)
    create_rule(acct, "Totals", {"market": "TOTAL"}, False)
    assert acct.links() == {}
    return acct, connection, first


def test_bulk_rule_applies_to_newly_synced_bets(make_settings: Any) -> None:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        acct, connection, first = _mock_account_with_rules(client)
        # The first ten include totals and are all at the mock book: they match both rules.
        assert any(leg.market == "total" for bet in acct.bet_rows() for leg in bet.legs)
        with frozen_service_clock():
            acct.sync(connection)
        rows = {bet.id: bet for bet in acct.bet_rows()}
        added = set(rows) - first
        # Hand-worked: the second import adds two straights, a spread and a total.
        assert sorted((rows[b].legs[0].market, rows[b].legs[0].selection) for b in added) == [
            ("spread", "Copper Ridge Kestrels +4.5"),
            ("total", "Over 2.5"),
        ]
        total = next(b for b in added if rows[b].legs[0].market == "total")
        assert tagged(acct, "Mock book") == dict.fromkeys(added, "rule")
        assert tagged(acct, "Totals") == {total: "rule"}
        assert not set(acct.links()) & first


def test_sync_hook_does_nothing_when_off_or_not_entitled(make_settings: Any) -> None:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        acct, connection, _ = _mock_account_with_rules(client)
        set_flags(app, bet_tags=False)
        recorder = _Statements()
        event.listen(app.state.engine, "before_cursor_execute", recorder)
        try:
            with frozen_service_clock():
                acct.sync(connection)
        finally:
            event.remove(app.state.engine, "before_cursor_execute", recorder)
        assert len(acct.bet_rows()) == 12
        assert acct.links() == {}
        # Off: one read of the flag, and nothing of F15's tables is touched.
        assert recorder.flag_reads_by_key()["bet_tags"] == 1
        assert not [s for s in recorder.seen if "bet_tag" in s]

    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        acct, connection, _ = _mock_account_with_rules(client, "grace@example.test")
        set_plan(app, acct.email, "free")  # the rules stay; free has no bulk rules
        with frozen_service_clock():
            acct.sync(connection)
        assert len(acct.bet_rows()) == 12
        assert acct.links() == {}


def test_rule_subjects_agree_on_rows_and_objects(make_settings: Any) -> None:
    """The rule predicate sees the same subject whether a bet is read as an object (the sync
    hook) or as rows (applying a rule to past bets): 200 seeded bets."""
    rng = random.Random(20261206)
    books = ["Summit (fictional)", "SUMMIT (fictional)", "Northline (fictional)", ""]
    markets = ["moneyline", "Spread", "TOTAL", "futures", "Moneyline"]
    leagues = ["nba", "NBA", "nfl", None]
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        acct = account(client)
        user_id = acct.user_id()
        with app.state.session_factory() as db:
            for n in range(200):
                legs = [
                    BetLeg(
                        position=i,
                        selection=f"Selection {n}-{i}",
                        market=rng.choice(markets),
                        league=rng.choice(leagues),
                        odds_decimal=rng.choice(["1.910000", "2.500000"]),
                    )
                    for i in range(rng.randint(1, 3))
                ]
                leagues_used = {leg.league for leg in legs if leg.league}
                db.add(
                    Bet(
                        user_id=user_id,
                        bet_type=rng.choice(["straight", "parlay", "sgp", "future"]),
                        status="pending",
                        sport=next(iter(leagues_used))
                        if len(leagues_used) == 1
                        else ("multi" if leagues_used else "unknown"),
                        sportsbook=rng.choice(books),
                        stake="10.00",
                        odds_decimal="2.000000",
                        odds_source="legs",
                        placed_at=client.app.state.provider.now(),  # type: ignore[attr-defined]
                        source=rng.choice(["manual", "sync"]),
                        legs=legs,
                    )
                )
            db.commit()
            from_rows = dict(subjects_of_user(db, user_id))
            objects = list(db.scalars(select(Bet).where(Bet.user_id == user_id)))
            assert len(objects) == 200
            for bet in objects:
                assert subject_of(bet) == from_rows[bet.id]
            # And the predicate gives one answer per bet whichever form it reads.
            rule = {"sportsbook": "summit (fictional)", "market": "spread"}
            assert sum(matches(rule, subject_of(bet)) for bet in objects) == sum(
                matches(rule, subject) for subject in from_rows.values()
            )
            assert isinstance(next(iter(from_rows.values())), Subject)


def _calls_in(tree: ast.AST) -> dict[str, set[str]]:
    """function name -> names it calls (``f()`` and ``x.f()``)."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            names = set()
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call):
                    func = inner.func
                    if isinstance(func, ast.Name):
                        names.add(func.id)
                    elif isinstance(func, ast.Attribute):
                        names.add(func.attr)
            found[node.name] = names
    return found


def test_every_caller_of_run_import_calls_the_hook() -> None:
    callers = []
    for path in SRC.rglob("*.py"):
        for name, calls in _calls_in(ast.parse(path.read_text())).items():
            if "run_import" in calls:
                callers.append((path.relative_to(SRC).as_posix(), name))
                assert "tag_new_bets" in calls, (path, name)
    assert callers == [("sync/router.py", "run_sync")]


def test_only_add_links_inserts_links() -> None:
    """``BetTagLink`` rows are created in one place: ``bettags.service.add_links``."""
    writers = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Name)
                    and inner.func.id in {"insert", "BetTagLink"}
                    and (
                        inner.func.id == "BetTagLink"
                        or any(isinstance(a, ast.Name) and a.id == "BetTagLink" for a in inner.args)
                    )
                ):
                    writers.append((path.relative_to(SRC).as_posix(), node.name))
    assert writers == [("bettags/service.py", "add_links")]


# ------------------------------------- Done when 2: fewer than 30 settled bets
def write_results_account(acct: Account) -> None:
    doc = fixture("results_account.json")
    ids = {name: acct.create_tag(name)["id"] for name in doc["tags"]}
    for bet in doc["bets"]:
        created = acct.create_bet(bet["create"])
        acct.set_tags(created["id"], [ids[name] for name in bet["tags"]])
        if bet.get("settle"):
            acct.settle(created["id"], bet["settle"])


def results_rows(acct: Account) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    body = acct.call("GET", "/v1/bet-tags/results")
    return body, {row["name"]: row for row in body["tags"]}


def test_tag_below_30_settled_bets_shows_not_enough_data(make_settings: Any) -> None:
    expected = fixture("results_expected.json")
    assert MIN_SETTLED_BETS == 30 == expected["min_settled_bets"]
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        acct = account(client)
        write_results_account(acct)
        body, rows = results_rows(acct)
        assert body["min_settled_bets"] == 30
        assert [row["name"] for row in body["tags"]] == ["Boost", "Hunch", "Own model"]
        for want in expected["rows"]:
            got = rows[want["name"]]
            assert {k: got[k] for k in want} == want, want["name"]
        hunch = rows["Hunch"]
        assert hunch["status"] == hunch["clv_status"] == "not_enough_data"
        for key in ("staked", "profit", "roi", "roi_low", "roi_high", "avg_clv"):
            assert hunch[key] is None
        assert "30" in body["note"]

        # A second account: 29 bets with an amount and 1 settled without one stay below
        # the line (unpriced 1); one more with an amount crosses it. Average CLV has its
        # own sample and line: the 29 bets carry a closing price, the others do not, so
        # CLV stays held back after ROI crosses, until a 30th bet with a closing price.
        other = account(client, "grace@example.test")
        settled = {
            "status": "settled",
            "result": "lost",
            "payout": "0.00",
            "profit": "-10.00",
            "settled_at": "2026-02-02T10:00:00.000000Z",
        }
        rows_in = [
            {
                "bet_id": f"h{n:02d}",
                "placed_at": f"2026-02-01T10:{n:02d}:00.000000Z",
                "tags": ["Hunch"],
                "cells": {**settled, "leg1_closing_odds_decimal": "1.900000"},
            }
            for n in range(29)
        ]
        no_amount = {**settled, "payout": "", "profit": ""}
        rows_in.append(
            {
                "bet_id": "h29",
                "placed_at": "2026-02-01T10:29:00.000000Z",
                "tags": ["Hunch"],
                "cells": no_amount,
            }
        )
        assert other.import_csv(csv_rows(rows_in))["imported"] == 30
        _, rows = results_rows(other)
        assert {k: rows["Hunch"][k] for k in ("settled", "counted", "unpriced", "status")} == {
            "settled": 30,
            "counted": 29,
            "unpriced": 1,
            "status": "not_enough_data",
        }
        assert (rows["Hunch"]["clv_sample"], rows["Hunch"]["clv_status"]) == (
            29,
            "not_enough_data",
        )
        one_more = {
            "bet_id": "h30",
            "placed_at": "2026-02-01T10:30:00.000000Z",
            "tags": ["Hunch"],
            "cells": {**settled, "result": "won", "payout": "20.00", "profit": "10.00"},
        }
        assert other.import_csv(csv_rows([one_more]))["imported"] == 1
        _, rows = results_rows(other)
        hunch = rows["Hunch"]
        assert (hunch["counted"], hunch["unpriced"], hunch["status"]) == (30, 1, "ok")
        # 29 lost and 1 won at 2.0: S = 300, P = -280, ROI = -0.933333 (hand-worked).
        assert (hunch["staked"], hunch["profit"], hunch["roi"]) == (300.0, -280.0, -0.933333)
        # ROI is shown; CLV, 29 in its sample, is still held back.
        assert (hunch["clv_sample"], hunch["clv_status"], hunch["avg_clv"]) == (
            29,
            "not_enough_data",
            None,
        )
        with_close = {
            "bet_id": "h31",
            "placed_at": "2026-02-01T10:31:00.000000Z",
            "tags": ["Hunch"],
            "cells": {**settled, "leg1_closing_odds_decimal": "1.900000"},
        }
        assert other.import_csv(csv_rows([with_close]))["imported"] == 1
        _, rows = results_rows(other)
        hunch = rows["Hunch"]
        # 30 bets taken at 2.000000 and closed at 1.900000: 2/1.9 - 1 = 0.052632 each.
        assert (hunch["clv_sample"], hunch["clv_status"], hunch["avg_clv"]) == (30, "ok", 0.052632)


# ---------------------------------------- Done when 3: CSV export and import
def test_tags_survive_csv_export_and_import(
    make_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also known as ``test_csv_round_trip_every_writer``: bets from every writer."""
    golden = (FIXTURES / "csv_expected.csv").read_bytes()
    monkeypatch.setattr(limits, "EXPORT_PAGE", 5)  # 21 bets: five pages, a tie across pages
    app = make_tags_app(make_settings, pages=csv_sync_pages())
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        source = account(client)
        refs = build_csv_account(source)
        exported = source.export_csv()
        assert with_refs(exported, refs).encode() == golden

        target = account(client, "grace@example.test")
        imported = 0
        for part, first_row in parts(exported, rows_per_part=7):
            result = target.import_csv(part, first_row=first_row)
            assert result["duplicates"] == 0
            imported += result["imported"]
        assert imported == 21
        again = target.export_csv()
        assert again.encode("utf-8") == exported.encode("utf-8")
        assert with_refs(again, refs).encode() == golden
        # The same tag names on every bet, linked by the import.
        assert sorted(t["name"] for t in target.tags()) == sorted(t["name"] for t in source.tags())
        assert {via for links in target.links().values() for _, via in links} == {"import"}
        assert sum(map(len, target.links().values())) == sum(map(len, source.links().values()))


def test_csv_reimport_is_idempotent(make_settings: Any) -> None:
    app = make_tags_app(make_settings, pages=csv_sync_pages())
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        source = account(client)
        build_csv_account(source)
        exported = source.export_csv()
        target = account(client, "grace@example.test")
        assert target.import_csv(exported)["imported"] == 21
        for acct in (source, target):
            before = acct.links()
            result = acct.import_csv(exported)
            assert (result["imported"], result["duplicates"]) == (0, 21)
            assert (result["tags_created"], result["tags_linked"]) == (0, 0)
            assert result["tags_linked_to_duplicates"] == 0
            assert acct.links() == before
            assert acct.export_csv() == exported
