"""Import-First Setup (F14): the routes' gates, the resolvers, the confirm's rules, and the
checks that keep F14 to its single enforcing points. Synthetic fixtures only; no wall
clock, no sleep."""

from __future__ import annotations

import ast
import json
import logging
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from oddvex_api.bets.schemas import BetCreate, BetLegIn
from oddvex_api.bets.service import create_bet
from oddvex_api.checkbet.matcher import _distinct_teams
from oddvex_api.checkbet.parser import Lexicon, SlipRefused, TeamName, fold_with_map, parse
from oddvex_api.checkbet.service import lexicon_of
from oddvex_api.db import AuditLog, Bet, ProfileSettings, User, WatchlistItem, new_id, utcnow
from oddvex_api.onboarding import proposal, resolve, service
from oddvex_api.onboarding.resolve import GAME, SELECTION, Sample, Teams
from oddvex_api.profile import catalog as profile_catalog
from oddvex_api.profile import service as profile_service
from oddvex_api.provenance.records import NO_RECORD
from oddvex_api.quant import onboarding as method
from oddvex_api.suppression.walkers import price_bearing_operations

from .check_my_bet_support import SLIPS
from .conftest import FROZEN_NOW, auth_headers
from .onboarding_support import (
    CONFIRM,
    FIXTURE_STAKES,
    PROPOSAL,
    SLIP_MATCHED,
    SLIP_NO_TEAM,
    SLIP_TOO_LONG,
    SLIP_UNKNOWN_BOOK,
    SYNC_PROPOSAL,
    connect_and_import,
    set_flags,
    statements,
    team,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"
PATHS = (PROPOSAL, CONFIRM)


@pytest.fixture
def on(app: FastAPI, client: TestClient) -> TestClient:
    set_flags(app)
    return client


def _user_id(client: TestClient, headers: dict[str, str]) -> str:
    return client.get("/v1/me", headers=headers).json()["id"]  # type: ignore[no-any-return]


# ------------------------------------------------------------------ flags and gates
@pytest.mark.parametrize("off", ["onboarding", "profile_settings"])
def test_both_routes_answer_404_while_a_flag_is_off_before_sign_in(
    app: FastAPI, client: TestClient, off: str
) -> None:
    set_flags(app)
    set_flags(app, off, enabled=False)
    for path in PATHS:
        for headers in ({}, auth_headers(client, f"x-{off}-{len(path)}@example.test")):
            answer = client.post(path, json={}, headers=headers)
            assert answer.status_code == 404, (path, answer.text)
            assert answer.json()["error"]["code"] == "feature_disabled"
            assert answer.json()["error"]["details"] == {"flag": off}


def test_flags_are_off_by_default(client: TestClient) -> None:
    assert client.get("/v1/flags").json()["flags"]["onboarding"] is False
    for path in PATHS:
        assert client.post(path, json={"source": "bets"}).json()["error"]["details"] == {
            "flag": "onboarding"
        }


def test_a_token_is_required_and_a_suspended_account_is_refused(
    app: FastAPI, on: TestClient
) -> None:
    for path in PATHS:
        assert on.post(path, json={"source": "bets"}).json()["error"]["code"] == (
            "not_authenticated"
        )
    sam = auth_headers(on, "sam@example.test")
    with app.state.session_factory() as db:
        user = db.get(User, _user_id(on, sam))
        assert user is not None
        user.status = "suspended"
        db.commit()
    for path in PATHS:
        answer = on.post(path, json={"source": "bets"}, headers=sam)
        assert answer.status_code == 401
        assert answer.json()["error"]["code"] == "account_suspended"


def test_every_plan_includes_the_entitlement(on: TestClient) -> None:
    headers = auth_headers(on, "plan@example.test")
    document = on.get("/v1/me/entitlements", headers=headers).json()
    assert document["features"]["onboarding"]["enabled"] is True


def test_the_body_is_checked(on: TestClient) -> None:
    headers = auth_headers(on, "body@example.test")
    for body in (
        {"source": "slip"},
        {"source": "bets", "text": "Harbor City Tides ML"},
        {"source": "slip", "text": ""},
        {"source": "slip", "text": "x" * 4001},
        {"source": "slip", "text": "Harbor City Tides ML\x07"},
        {"source": "other"},
        {"source": "bets", "extra": 1},
    ):
        answer = on.post(PROPOSAL, json=body, headers=headers)
        assert answer.status_code == 422, body
        assert answer.json()["error"]["code"] == "validation_error"
    for body in (
        {"profile": {"books_held": ["northline"]}},
        {"profile": {"odds_format": "decimal"}},
        {"profile": {"unit_size": 0}},
        {"profile": {"unit_size": "20"}},
        {"watchlist": [{"kind": "player", "ref_id": "plr_nba_hct_1"}]},
        {"books_add": ["northline"] * 21},
    ):
        answer = on.post(CONFIRM, json=body, headers=headers)
        assert answer.status_code == 422, body
        assert answer.json()["error"]["code"] == "validation_error"


# ------------------------------------------------------------------------ the slip
def test_slip_errors_pass_through_from_check_my_bet(on: TestClient) -> None:
    headers = auth_headers(on, "slips@example.test")
    for text, code in ((SLIP_TOO_LONG, "slip_too_long"), ("Stake $20", "no_legs_found")):
        answer = on.post(PROPOSAL, json={"source": "slip", "text": text}, headers=headers)
        assert answer.status_code == 422
        assert answer.json()["error"]["code"] == code


def test_a_slip_with_an_unknown_book_and_no_stake(on: TestClient) -> None:
    headers = auth_headers(on, "unknown-book@example.test")
    body = on.post(
        PROPOSAL, json={"source": "slip", "text": SLIP_UNKNOWN_BOOK}, headers=headers
    ).json()
    assert body["books"] == []
    assert body["unmatched_sportsbooks"] == [{"name": "Riverbend", "bets": 1}]
    assert [t["team_id"] for t in body["teams"]] == ["team_nba_hct"]
    assert body["unit_size"]["amount"] is None
    assert body["unit_size"]["sample_size"] == 0
    assert body["unit_size"]["reason"] == "no_stakes"


def test_a_slip_with_no_team(on: TestClient) -> None:
    headers = auth_headers(on, "no-team@example.test")
    body = on.post(PROPOSAL, json={"source": "slip", "text": SLIP_NO_TEAM}, headers=headers).json()
    assert body["teams"] == [] and body["teams_more"] == 0
    assert (body["unit_size"]["amount"], body["unit_size"]["sample_size"]) == (10.0, 1)


def test_a_slip_stake_of_any_length_is_out_of_range_not_an_error(on: TestClient) -> None:
    headers = auth_headers(on, "huge@example.test")
    # 31 digits, more than a cent can be rounded at; F01's stake pattern reads it.
    text = "Winterbourne Lodestars ML -120\nStake $1" + ",000" * 10 + "\nBook: Northline"
    answer = on.post(PROPOSAL, json={"source": "slip", "text": text}, headers=headers)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["unit_size"]["amount"], body["unit_size"]["reason"]) == (None, "out_of_range")
    assert body["unit_size"]["sample_size"] == 1
    # The rest of the proposal is still there.
    assert [t["team_id"] for t in body["teams"]] == ["team_nhl_wtb"]
    assert [b["key"] for b in body["books"]] == ["northline"]


def test_no_slip_text_is_logged(on: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    # The "oddvex" logger does not propagate (logging_config.py), so the capture handler is
    # put on the feature's logger itself.
    headers = auth_headers(on, "logs@example.test")
    logger = logging.getLogger("oddvex.onboarding")
    caplog.set_level(logging.INFO, logger="oddvex.onboarding")
    logger.addHandler(caplog.handler)
    try:
        answer = on.post(PROPOSAL, json={"source": "slip", "text": SLIP_MATCHED}, headers=headers)
    finally:
        logger.removeHandler(caplog.handler)
    assert answer.status_code == 200
    records = [r for r in caplog.records if r.name == "oddvex.onboarding"]
    assert records and {r.getMessage() for r in records} == {"onboarding_proposal"}
    for record in records:
        everything = json.dumps({k: str(v) for k, v in vars(record).items()})
        for word in ("Winterbourne", "Frostholm", "Northline", "Stake"):
            assert word not in everything, word


# ------------------------------------------------------------------ the resolvers
def _lexicon(*teams: tuple[str, str, str | None, str | None]) -> Lexicon:
    return Lexicon(
        [TeamName(tid, "nba", name, city, nick, None) for tid, name, city, nick in teams],
        [],
        [],
        [],
    )


def _teams_of(lexicon: Lexicon, *texts: str) -> list[str]:
    found = Teams(lexicon)
    for n, text in enumerate(texts):
        found.add_text(n, 0, SELECTION, text)
    return [t.team_id for t in found.ranked(set(), 10).listed]


def test_the_team_matcher_follows_check_my_bet() -> None:
    lexicon = _lexicon(
        ("a", "Port Ash Rovers", "Port Ash", "Rovers"),
        ("b", "Port Ash Comets", "Port Ash", "Comets"),
        ("c", "Bay", None, None),
        ("d", "Bay Hawks", "Bay City", "Hawks"),
        ("e", "St. Elm (North) Owls", "St. Elm (North)", "Owls"),
    )
    # A city of two teams names neither; the full name still does.
    assert _teams_of(lexicon, "Port Ash ML") == []
    assert _teams_of(lexicon, "Port Ash Rovers ML") == ["a"]
    # The longest alias wins at a position; a name inside a longer word does not match.
    assert _teams_of(lexicon, "Bay Hawks -3") == ["d"]
    assert _teams_of(lexicon, "Bayside ML") == []
    # A name with a full stop and parentheses matches only literally (re.escape).
    assert _teams_of(lexicon, "St. Elm (North) Owls ML") == ["e"]
    assert _teams_of(lexicon, "StX Elm North Owls") == ["e"]  # the nickname alone
    assert _teams_of(lexicon, "StX ElmX (North)") == []


def test_the_team_matcher_agrees_with_check_my_bet_on_its_fifty_slips(app: FastAPI) -> None:
    lexicon = lexicon_of(app.state.provider)
    compared = 0
    for slip in SLIPS:
        try:
            parsed = parse(slip["text"], lexicon)
        except SlipRefused:
            continue
        for leg in parsed.legs:
            found = Teams(lexicon)
            found.add_text(0, 0, SELECTION, leg.text)
            ours = [t.team_id for t in found.ranked(set(), 99).listed]
            assert sorted(ours) == sorted(_distinct_teams(leg)), leg.text
            compared += 1
    assert len(SLIPS) == 50 and compared >= 50


def test_ranking_selection_first_then_bets_then_first_seen() -> None:
    lexicon = _lexicon(
        ("a", "Alpha Owls", None, None),
        ("b", "Bravo Elks", None, None),
        ("c", "Coral Jays", None, None),
        ("d", "Delta Rams", None, None),
    )
    found = Teams(lexicon)
    found.add_text(0, 0, GAME, "Alpha Owls at Bravo Elks")
    found.add_text(0, 0, SELECTION, "Coral Jays ML")
    found.add_text(1, 0, GAME, "Bravo Elks at Delta Rams")
    found.add_text(2, 0, SELECTION, "Delta Rams ML")
    found.add_text(2, 1, SELECTION, "Delta Rams ML")  # counted once per bet
    ranked = found.ranked(set(), 10)
    # Selection teams (c, d) first; d is named by two bets, c by one; then game-only teams:
    # b by two bets, then a.
    assert [(t.team_id, t.bets) for t in ranked.listed] == [
        ("d", 2),
        ("c", 1),
        ("b", 2),
        ("a", 1),
    ]
    limited = found.ranked({"c"}, 2)
    assert [t.team_id for t in limited.listed] == ["d", "b"]
    assert (limited.already_watched, limited.more) == (1, 1)


def _books_provider(n: int) -> Any:
    books = [SimpleNamespace(key=f"book{i}", name=f"Book Number {i}") for i in range(n)]
    return SimpleNamespace(list_sportsbooks=lambda: books)


def test_books_are_matched_counted_and_bounded() -> None:
    provider = _books_provider(25)
    texts = ["Book Number 3", "book3", "BOOK2", "Riverbend", "riverbend", "Nowhere", "", None]
    texts += [f"Other {i}" for i in range(6)]
    samples = [Sample(i, None, None, text) for i, text in enumerate(texts)]
    found = resolve.books(samples, provider, ["book2"], room=1, unmatched_limit=5)
    assert [(b.key, b.bets) for b in found.listed] == [("book3", 2)]
    assert (found.already_held, found.more) == (1, 0)
    assert found.unmatched[0] == ("Riverbend", 2)
    assert len(found.unmatched) == 5
    many = [Sample(i, None, None, f"book{i}") for i in range(25)]
    held = [f"book{i}" for i in range(18)]
    bounded = resolve.books(many, provider, held, room=2, unmatched_limit=5)
    assert [b.key for b in bounded.listed] == ["book18", "book19"]
    assert (bounded.already_held, bounded.more) == (18, 5)


def test_a_book_whose_name_folds_to_two_books_is_not_matched() -> None:
    books = [SimpleNamespace(key="north", name="Summit"), SimpleNamespace(key="summit", name="X")]
    provider = SimpleNamespace(list_sportsbooks=lambda: books)
    found = resolve.books([Sample(0, None, None, "Summit")], provider, [], 20, 5)
    assert found.listed == [] and found.unmatched == [("Summit", 1)]


# ----------------------------------------------------------- the user's own bets
def _add_bets(app: FastAPI, user_id: str, stakes: list[int], sportsbook: str = "Northline") -> None:
    with app.state.session_factory() as db:
        for n, stake in enumerate(stakes):
            data = BetCreate(
                legs=[BetLegIn(selection="Harbor City Tides ML", market="moneyline", odds=-110)],
                stake=stake,
                sportsbook=sportsbook,
                placed_at=FROZEN_NOW - timedelta(hours=n + 1),
            )
            db.add(create_bet(user_id, data, record=NO_RECORD))
        db.commit()


def test_only_the_hundred_most_recent_bets_are_read(app: FastAPI, on: TestClient) -> None:
    set_flags(app, "calculation_provenance")
    headers = auth_headers(on, "many@example.test")
    user_id = _user_id(on, headers)
    # Newest first: 100 bets of 1 to 100 dollars, then five older bets of 900 dollars.
    _add_bets(app, user_id, [*range(1, 101), 900, 900, 900, 900, 900])
    answer = on.post(
        PROPOSAL, json={"source": "bets"}, params={"provenance": "true"}, headers=headers
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["bets_considered"] == 100
    unit = body["unit_size"]
    stakes = unit["provenance"]["inputs"]["stakes"]
    with app.state.session_factory() as db:
        newest = db.execute(
            select(Bet.stake, Bet.placed_at)
            .where(Bet.user_id == user_id)
            .order_by(Bet.placed_at.desc(), Bet.id.desc())
            .limit(100)
        ).all()
    assert stakes == [f"{row.stake:.2f}" for row in newest]
    assert "900.00" not in stakes
    assert (unit["amount"], unit["sample_size"]) == (50.5, 100)
    assert unit["bets_from"] == (FROZEN_NOW - timedelta(hours=100)).isoformat().replace(
        "+00:00", "Z"
    )
    assert body["books"] == [{"key": "northline", "name": "Northline", "bets": 100}]
    assert body["teams"] == [
        {"team_id": "team_nba_hct", "name": "Harbor City Tides", "league": "nba", "bets": 100}
    ]


def test_another_users_bets_are_never_read(app: FastAPI, on: TestClient) -> None:
    mine = auth_headers(on, "mine@example.test")
    theirs = auth_headers(on, "theirs@example.test")
    _add_bets(app, _user_id(on, theirs), [5, 6, 7])
    body = on.post(PROPOSAL, json={"source": "bets"}, headers=mine).json()
    assert body["bets_considered"] == 0 and body["teams"] == [] and body["books"] == []
    assert body["unit_size"]["reason"] == "no_stakes"


def test_watched_teams_and_held_books_are_counted_not_listed(on: TestClient) -> None:
    headers = auth_headers(on, "held@example.test")
    assert (
        on.patch("/v1/me/profile", json={"books_held": ["northline"]}, headers=headers).status_code
        == 200
    )
    on.post("/v1/watchlist", json=team("team_nhl_frh"), headers=headers)
    body = on.post(PROPOSAL, json={"source": "slip", "text": SLIP_MATCHED}, headers=headers).json()
    assert body["books"] == [] and body["books_already_held"] == 1
    assert [t["team_id"] for t in body["teams"]] == ["team_nhl_wtb"]
    assert body["teams_already_watched"] == 1


def test_the_stored_state_is_reported_and_never_suggested(on: TestClient) -> None:
    headers = auth_headers(on, "state@example.test")
    on.patch("/v1/me/profile", json={"state": "NJ"}, headers=headers)
    body = on.post(PROPOSAL, json={"source": "slip", "text": SLIP_MATCHED}, headers=headers).json()
    assert body["state"]["current"] == "NJ"
    assert body["state"]["suggested"] is None and body["state"]["reason"] == "not_derivable"


def test_one_proposal_per_account_at_a_time(make_app: Any) -> None:
    from oddvex_api.ratelimit import _in_progress

    app = make_app(rate_limit_enabled=True)
    with TestClient(app) as client:
        set_flags(app)
        headers = auth_headers(client, "busy@example.test")
        user_id = _user_id(client, headers)
        counter = _in_progress(app, "onboarding_proposal")
        assert counter.enter(user_id, 1)
        try:
            busy = client.post(PROPOSAL, json={"source": "bets"}, headers=headers)
            assert busy.status_code == 429
            assert busy.json()["error"]["code"] == "rate_limited"
            assert "Retry-After" in busy.headers
            other = auth_headers(client, "free@example.test")
            assert client.post(PROPOSAL, json={"source": "bets"}, headers=other).status_code == 200
        finally:
            counter.leave(user_id)
        assert client.post(PROPOSAL, json={"source": "bets"}, headers=headers).status_code == 200


def test_proposals_share_check_my_bets_per_address_limit(make_app: Any) -> None:
    # Both run F01's parser and matcher, the costly part of a proposal (about 0.4 to 0.6 s
    # of CPU for the bounds account), so they share F01's per-address bucket.
    app = make_app(rate_limit_enabled=True, rate_limit_check_my_bet_per_minute=3)
    with TestClient(app) as client:
        headers = auth_headers(client, "often@example.test")
        # While a flag is off the answer is 404 and nothing is counted.
        for _ in range(3):
            assert (
                client.post(PROPOSAL, json={"source": "bets"}, headers=headers).status_code == 404
            )
        set_flags(app)
        bodies = [{"source": "bets"}, {"source": "slip", "text": SLIP_MATCHED}]
        codes = [
            client.post(PROPOSAL, json=bodies[n % 2], headers=headers).status_code for n in range(3)
        ]
        assert codes == [200, 200, 200]
        # Another account from the same address shares the bucket.
        other = auth_headers(client, "often-too@example.test")
        refused = client.post(
            PROPOSAL, json={"source": "slip", "text": SLIP_MATCHED}, headers=other
        )
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "rate_limited"
        assert "Retry-After" in refused.headers


# ------------------------------------------------------------- the method
def test_the_method_bounds_equal_the_profile_bounds_today() -> None:
    assert method.FLOOR == profile_service.MIN_UNIT_SIZE
    assert method.CEILING == profile_catalog.MAX_UNIT_SIZE


def test_the_reason_is_the_methods_reason(on: TestClient) -> None:
    headers = auth_headers(on, "reasons@example.test")
    for text in (SLIP_MATCHED, SLIP_NO_TEAM, SLIP_UNKNOWN_BOOK, "Harbor City Tides ML\nStake $0"):
        unit = on.post(PROPOSAL, json={"source": "slip", "text": text}, headers=headers).json()[
            "unit_size"
        ]
        stakes = [] if unit["sample_size"] == 0 else None
        if stakes is None:
            stake = re.search(r"Stake \$(\d+)", text)
            assert stake is not None
            stakes = [f"{int(stake.group(1)):.2f}"]
        out = method.unit_size(stakes)
        assert (unit["amount"], unit["sample_size"], unit["reason"]) == (
            out["unit_size"],
            out["sample_size"],
            out["reason"],
        )


# ----------------------------------------------------------------- the confirm
def test_a_second_identical_confirm_changes_nothing(app: FastAPI, on: TestClient) -> None:
    headers = auth_headers(on, "twice@example.test")
    user_id = _user_id(on, headers)
    body = {
        "profile": {"state": "NJ", "unit_size": 20.0},
        "books_add": ["northline"],
        "watchlist": [team("team_nhl_frh"), team("team_nhl_frh")],
    }
    first = on.post(CONFIRM, json=body, headers=headers).json()
    assert [w["created"] for w in first["watchlist"]] == [True]
    second = on.post(CONFIRM, json=body, headers=headers)
    assert second.status_code == 200
    assert second.json()["profile"] == first["profile"]
    assert [(w["id"], w["created"]) for w in second.json()["watchlist"]] == [
        (first["watchlist"][0]["id"], False)
    ]
    with app.state.session_factory() as db:
        rows = [
            row
            for row in db.scalars(select(AuditLog).where(AuditLog.user_id == user_id)).all()
            if row.action.startswith(("profile.", "watchlist."))
        ]
    by_action = {(r.action, json.dumps(r.details, sort_keys=True)) for r in rows}
    assert by_action == {
        ("profile.update", json.dumps({"fields": ["books_held", "state", "unit_size"]})),
        ("watchlist.add", json.dumps({"kind": "team", "ref_id": "team_nhl_frh"}, sort_keys=True)),
    }
    assert len(rows) == 2


def test_books_are_added_to_those_held_in_provider_order(on: TestClient) -> None:
    headers = auth_headers(on, "union@example.test")
    on.patch("/v1/me/profile", json={"books_held": ["summit"]}, headers=headers)
    answer = on.post(CONFIRM, json={"books_add": ["northline"]}, headers=headers).json()
    assert answer["profile"]["books_held"] == ["northline", "summit"]
    version = answer["profile"]["version"]
    again = on.post(CONFIRM, json={"books_add": ["summit"]}, headers=headers).json()
    assert again["profile"]["books_held"] == ["northline", "summit"]
    assert again["profile"]["version"] == version


def _store_books(app: FastAPI, user_id: str, keys: list[str]) -> None:
    """Store ``keys`` as they are, as if the provider had listed them when they were saved."""
    with app.state.session_factory() as db:
        db.execute(
            update(ProfileSettings)
            .where(ProfileSettings.user_id == user_id)
            .values(books_held=keys)
        )
        db.commit()


def _stored_books(app: FastAPI, user_id: str) -> list[str]:
    with app.state.session_factory() as db:
        return list(
            db.scalar(select(ProfileSettings.books_held).where(ProfileSettings.user_id == user_id))
        )


def test_a_stored_book_the_provider_no_longer_lists_is_never_removed(
    app: FastAPI, on: TestClient
) -> None:
    headers = auth_headers(on, "stale@example.test")
    user_id = _user_id(on, headers)
    assert on.patch("/v1/me/profile", json={"books_held": ["summit"]}, headers=headers).is_success
    _store_books(app, user_id, ["summit", "oldbook_gone"])
    answer = on.post(CONFIRM, json={"books_add": ["northline"]}, headers=headers)
    assert answer.status_code == 200, answer.text
    # The answer shows the books the provider lists; the stored list keeps the old key.
    assert answer.json()["profile"]["books_held"] == ["northline", "summit"]
    assert _stored_books(app, user_id) == ["northline", "summit", "oldbook_gone"]
    # Adding a key already held writes nothing, and the old key still counts as stored.
    version = answer.json()["profile"]["version"]
    again = on.post(CONFIRM, json={"books_add": ["summit"]}, headers=headers).json()
    assert again["profile"]["version"] == version
    assert _stored_books(app, user_id) == ["northline", "summit", "oldbook_gone"]


def test_stored_books_the_provider_no_longer_lists_count_toward_the_limit(
    app: FastAPI, on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = app.state.provider
    shipped = provider.list_sportsbooks()
    extra = [
        shipped[0].model_copy(
            update={"id": f"fixbook{n}", "key": f"fixbook{n}", "name": f"Fix {n}"}
        )
        for n in range(20)
    ]
    monkeypatch.setattr(provider, "list_sportsbooks", lambda: [*shipped, *extra])
    headers = auth_headers(on, "stale-room@example.test")
    user_id = _user_id(on, headers)
    keys = [b.key for b in provider.list_sportsbooks()]
    assert on.patch("/v1/me/profile", json={"books_held": keys[:1]}, headers=headers).is_success
    # 18 stored keys, 17 of them no longer listed: room for 2.
    _store_books(app, user_id, keys[:1] + [f"gone{n}" for n in range(17)])
    _add_bets(app, user_id, [10, 10, 10, 10], sportsbook="Fix 0")
    _add_bets(app, user_id, [10, 10, 10], sportsbook="Fix 1")
    _add_bets(app, user_id, [10, 10], sportsbook="Fix 2")
    found = on.post(PROPOSAL, json={"source": "bets"}, headers=headers).json()
    assert [b["key"] for b in found["books"]] == ["fixbook0", "fixbook1"]
    assert (found["books_already_held"], found["books_more"]) == (0, 1)
    refused = on.post(CONFIRM, json={"books_add": keys[6:9]}, headers=headers)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "too_many_books"
    assert refused.json()["error"]["details"] == {"max_books": 20, "room": 2}
    # The message says why the room is smaller than the books the user can see.
    assert refused.json()["error"]["message"] == (
        "A profile holds at most 20 sportsbooks, counting any OddVex no longer lists."
    )
    fits = on.post(CONFIRM, json={"books_add": keys[6:8]}, headers=headers)
    assert fits.status_code == 200, fits.text
    assert len(_stored_books(app, user_id)) == 20


def test_every_team_a_confirm_adds_is_charged_to_the_writes_limit(make_app: Any) -> None:
    # The confirm counts once in the writes bucket, like every write route, and once more
    # for each team it adds, so each audit row it writes is charged (a profile.update row
    # for the request, a watchlist.add row for each team).
    app = make_app(rate_limit_enabled=True, rate_limit_user_writes_per_minute=5)
    teams = [team(t.id) for t in app.state.provider.list_teams()[:5]]
    with TestClient(app) as client:
        set_flags(app)
        four = auth_headers(client, "four@example.test")
        fits = client.post(
            CONFIRM, json={"profile": {"state": "NJ"}, "watchlist": teams[:4]}, headers=four
        )
        assert fits.status_code == 200, fits.text
        # The bucket is now full: even a confirm of one field is refused.
        again = client.post(CONFIRM, json={"profile": {"state": "NY"}}, headers=four)
        assert again.status_code == 429
        five = auth_headers(client, "five@example.test")
        refused = client.post(CONFIRM, json={"watchlist": teams}, headers=five)
        assert refused.status_code == 429, refused.text
        assert refused.json()["error"]["code"] == "rate_limited"
        assert "Retry-After" in refused.headers
        assert client.get("/v1/watchlist", headers=five).json()["items"] == []
    app = make_app(rate_limit_enabled=True, rate_limit_user_writes_per_minute=3)
    with TestClient(app) as client:
        set_flags(app)
        headers = auth_headers(client, "twice@example.test")
        assert client.post(CONFIRM, json={"watchlist": teams[:1]}, headers=headers).is_success
        # 2 of 3 used; the same team again costs only the request.
        assert client.post(CONFIRM, json={"watchlist": teams[:1]}, headers=headers).is_success


def test_watchlist_room_is_checked_before_any_write(app: FastAPI, on: TestClient) -> None:
    headers = auth_headers(on, "room@example.test")
    user_id = _user_id(on, headers)
    with app.state.session_factory() as db:
        for n in range(195):
            db.add(
                WatchlistItem(
                    id=new_id(),
                    user_id=user_id,
                    kind="event",
                    ref_id=f"evt_fixture_{n}",
                    label=f"Fixture {n}",
                    created_at=utcnow(),
                )
            )
        db.commit()
    teams = [t.id for t in app.state.provider.list_teams()][:6]
    refused = on.post(
        CONFIRM,
        json={"profile": {"state": "NJ"}, "watchlist": [team(t) for t in teams]},
        headers=headers,
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["details"] == {"max_items": 200, "room": 5}
    assert on.get("/v1/me/profile", headers=headers).json()["version"] == 0
    fits = on.post(CONFIRM, json={"watchlist": [team(t) for t in teams[:5]]}, headers=headers)
    assert fits.status_code == 200, fits.text


def test_a_watchlist_filled_elsewhere_mid_confirm_reports_the_room(
    app: FastAPI, on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = auth_headers(on, "race@example.test")
    user_id = _user_id(on, headers)

    def item(n: int) -> WatchlistItem:
        return WatchlistItem(
            id=new_id(),
            user_id=user_id,
            kind="event",
            ref_id=f"evt_fixture_{n}",
            label=f"Fixture {n}",
            created_at=utcnow(),
        )

    with app.state.session_factory() as db:
        db.add_all(item(n) for n in range(197))
        db.commit()
    real = service.add_item
    calls = {"n": 0}

    def filled_elsewhere_first(*args: Any, **kwargs: Any) -> Any:
        # After the confirm's check (197 + 3 fit) and before its first insert, another
        # request (POST /v1/watchlist, which takes no account lock) adds one item.
        calls["n"] += 1
        if calls["n"] == 1:
            with app.state.session_factory() as other:
                other.add(item(197))
                other.commit()
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "add_item", filled_elsewhere_first)
    teams = [team("team_nhl_frh"), team("team_mlb_snh"), team("team_soccer_csr")]
    refused = on.post(CONFIRM, json={"watchlist": teams}, headers=headers)
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "watchlist_full"
    # Two teams went in before the third was refused; once the confirm is rolled back
    # 198 items stay, so the room is 2, as the confirm's own check would report.
    assert calls["n"] == 3
    assert refused.json()["error"]["details"] == {"max_items": 200, "room": 2}
    with app.state.session_factory() as db:
        kinds = db.scalars(select(WatchlistItem.kind).where(WatchlistItem.user_id == user_id)).all()
    assert len(kinds) == 198 and "team" not in kinds
    monkeypatch.setattr(service, "add_item", real)
    fits = on.post(CONFIRM, json={"watchlist": teams[:2]}, headers=headers)
    assert fits.status_code == 200, fits.text


def test_an_account_deleted_mid_confirm_answers_401(
    app: FastAPI, on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = auth_headers(on, "gone@example.test")
    board: Any = SimpleNamespace(provider=app.state.provider)
    body = service.OnboardingConfirmIn.model_validate({"profile": {"state": "NJ"}})
    with app.state.session_factory() as db, pytest.raises(profile_service.ProfileOwnerMissing):
        service.confirm(
            db,
            None,  # type: ignore[arg-type]
            board,
            "no-such-user",
            body,
            FROZEN_NOW,
            dollar_view_flag=False,
            clear_allowed=lambda: False,
        )

    def gone(*args: Any, **kwargs: Any) -> Any:
        raise profile_service.ProfileOwnerMissing("x")

    monkeypatch.setattr(service, "confirm", gone)
    answer = on.post(CONFIRM, json={"profile": {"state": "NJ"}}, headers=headers)
    assert answer.status_code == 401
    assert answer.json()["error"]["code"] == "invalid_token"


def test_an_invalid_unit_size_saves_nothing(on: TestClient) -> None:
    headers = auth_headers(on, "cents@example.test")
    answer = on.post(
        CONFIRM,
        json={"profile": {"unit_size": 0.004}, "watchlist": [team("team_nhl_frh")]},
        headers=headers,
    )
    assert answer.status_code == 422
    assert answer.json()["error"]["code"] == "invalid_unit_size"
    assert on.get("/v1/watchlist", headers=headers).json()["items"] == []


#: P0.4's details of ``invalid_unit_size``, which the confirm repeats.
UNIT_SIZE_DETAILS = {"min_unit_size": "0.01", "max_unit_size": 1_000_000}


def test_a_fraction_of_a_cent_is_refused_and_nothing_is_saved(app: FastAPI, on: TestClient) -> None:
    # The confirm stores exactly what it is sent, or nothing: an amount it could only store
    # rounded (P0.4 stores cents, rounded half up) is refused, never rounded.
    headers = auth_headers(on, "fraction@example.test")
    user_id = _user_id(on, headers)
    for amount in (22.505, 22.501, 10.999, 0.004, 0.001, 1e-05, 999_999.995):
        answer = on.post(
            CONFIRM,
            json={
                "profile": {"state": "NJ", "unit_size": amount},
                "books_add": ["northline"],
                "watchlist": [team("team_nhl_frh")],
            },
            headers=headers,
        )
        assert answer.status_code == 422, (amount, answer.text)
        error = answer.json()["error"]
        assert (error["code"], error["details"]) == ("invalid_unit_size", UNIT_SIZE_DETAILS)
    assert on.get("/v1/me/profile", headers=headers).json()["version"] == 0
    assert on.get("/v1/watchlist", headers=headers).json()["items"] == []
    with app.state.session_factory() as db:
        actions = db.scalars(select(AuditLog.action).where(AuditLog.user_id == user_id)).all()
    assert not {"profile.update", "watchlist.add"} & set(actions), actions


def test_the_confirm_stores_the_unit_size_exactly_as_sent(on: TestClient) -> None:
    headers = auth_headers(on, "exact@example.test")
    for amount in (0.01, 0.1, 22.5, 22.51, 22.5, 999_999.99, 1_000_000.0):
        answer = on.post(CONFIRM, json={"profile": {"unit_size": amount}}, headers=headers)
        assert answer.status_code == 200, (amount, answer.text)
        assert answer.json()["profile"]["unit_size"] == amount
        assert on.get("/v1/me/profile", headers=headers).json()["unit_size"] == amount


def test_a_refused_unit_size_is_charged_only_as_the_request(make_app: Any) -> None:
    # The unit size is checked before the per-team charges, so a refused confirm costs the
    # writes bucket only the route's own count, whatever teams it carried.
    app = make_app(rate_limit_enabled=True, rate_limit_user_writes_per_minute=4)
    teams = [team("team_nhl_frh"), team("team_mlb_snh")]
    with TestClient(app) as client:
        set_flags(app)
        headers = auth_headers(client, "charged@example.test")
        for amount in (0.004, 22.505):
            refused = client.post(
                CONFIRM,
                json={"profile": {"unit_size": amount}, "watchlist": teams},
                headers=headers,
            )
            assert refused.status_code == 422, (amount, refused.text)
        # 2 of 4 used: one team costs the request and the team.
        fits = client.post(CONFIRM, json={"watchlist": teams[:1]}, headers=headers)
        assert fits.status_code == 200, fits.text


# -------------------------------------------------- the single enforcing points
def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == name
    ]


def test_one_writer_and_one_commit() -> None:
    package = SRC / "onboarding"
    writers = {"update_profile", "add_item", "write_audit"}
    for path in sorted(package.glob("*.py")):
        tree = ast.parse(path.read_text())
        assert not _calls(tree, "rollback"), path.name
        if path.name == "service.py":
            continue
        imported = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        assert not imported & writers, (path.name, imported & writers)
        on_session = [
            call
            for name in ("add", "commit", "flush", "delete")
            for call in _calls(tree, name)
            if isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in ("db", "session")
        ]
        assert not on_session, path.name
        for call in _calls(tree, "execute"):
            first = call.args[0] if call.args else None
            name = getattr(getattr(first, "func", None), "id", "")
            assert name not in ("insert", "update", "delete"), path.name
    tree = ast.parse((package / "service.py").read_text())
    confirm = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "confirm"
    )
    commits = _calls(confirm, "commit")
    assert len(commits) == 1 and len(_calls(tree, "commit")) == 1
    # The commit is the last database call of ``confirm``.
    last_db = max(
        (c for c in ast.walk(confirm) if isinstance(c, ast.Call)),
        key=lambda c: (c.lineno, c.col_offset),
    )
    assert last_db is commits[0] or last_db.lineno <= commits[0].lineno
    watchlist = ast.parse((SRC / "watchlist" / "service.py").read_text())
    assert not _calls(watchlist, "commit") and not _calls(watchlist, "rollback")


def test_the_proposal_sends_no_write_and_few_statements(app: FastAPI, on: TestClient) -> None:
    headers = auth_headers(on, "count@example.test")
    connect_and_import(on, headers)
    with statements(app) as seen:
        answer = on.post(PROPOSAL, json={"source": "bets"}, headers=headers)
    assert answer.status_code == 200 and answer.json() == SYNC_PROPOSAL
    assert [s for s in seen if s.split(" ", 1)[0] in ("INSERT", "UPDATE", "DELETE")] == []
    assert len(seen) <= 16, seen


def test_the_confirm_statement_budget(app: FastAPI, on: TestClient) -> None:
    headers = auth_headers(on, "budget@example.test")
    teams = [t.id for t in app.state.provider.list_teams()][:10]
    body = {
        "profile": {"state": "NJ", "unit_size": 20.0},
        "books_add": ["northline"],
        "watchlist": [team(t) for t in teams],
    }
    with statements(app) as seen:
        answer = on.post(CONFIRM, json=body, headers=headers)
    assert answer.status_code == 200, answer.text
    assert len(seen) <= 80, len(seen)


# ----------------------------------------------------------------------- P0.6
def test_neither_answer_can_hold_a_price(client: TestClient) -> None:
    found = price_bearing_operations(client.get("/openapi.json").json())
    assert "propose_onboarding" not in found and "confirm_onboarding" not in found
    assert "check_bet_slip" in found  # the walker does find prices


def test_quiet_mode_changes_nothing_in_f14(app: FastAPI, on: TestClient) -> None:
    from oddvex_api.db import Notification

    set_flags(app, "suppression_hook")
    headers = auth_headers(on, "quiet@example.test")
    user_id = _user_id(on, headers)
    connect_and_import(on, headers)
    loud = on.post(PROPOSAL, json={"source": "bets"}, headers=headers)
    with app.state.session_factory() as db:
        profile_service.set_quiet(db, user_id, on=True, source="user", now=FROZEN_NOW)
        db.commit()
        notes = len(db.scalars(select(Notification.id)).all())
    quiet = on.post(PROPOSAL, json={"source": "bets"}, headers=headers)
    assert quiet.status_code == 200 and quiet.json() == loud.json()
    assert "X-OddVex-Suppressed" not in quiet.headers
    confirmed = on.post(CONFIRM, json={"watchlist": [team("team_nhl_frh")]}, headers=headers)
    assert confirmed.status_code == 200
    assert confirmed.json()["profile"]["quiet"]["on"] is True
    with app.state.session_factory() as db:
        # F14 sends nothing: no notification row was added by either route.
        assert len(db.scalars(select(Notification.id)).all()) == notes
    today = on.get("/v1/me/today", headers=headers).json()
    assert all(card["kind"] not in ("alert_reached",) for card in today["cards"])


# ----------------------------------------------------------------------- copy
_NOT_SAID = ("place a bet", "bet now", "start betting", "next bet", "bonus", "boost")
_CLIENT_FILES = (
    "apps/web/src/components/app/onboarding.tsx",
    "apps/web/src/app/app/welcome/page.tsx",
    "apps/web/src/lib/onboarding.ts",
    "apps/mobile/src/screens/welcome.tsx",
)


def test_f14_copy_never_urges_a_bet() -> None:
    repo = SRC.parents[3]
    texts = [
        (SRC / "onboarding" / "copy.py").read_text(),
        (SRC / "onboarding" / "router.py").read_text(),
    ]
    for relative in _CLIENT_FILES:
        path = repo / relative
        assert path.exists(), relative
        texts.append(path.read_text())
    for text in texts:
        lowered = text.lower()
        for phrase in _NOT_SAID:
            assert phrase not in lowered, phrase


# ------------------------------------------------------------------- bounds
def test_the_constants_bound_one_request() -> None:
    assert proposal.RECENT_BETS * proposal.MAX_LEGS_PER_BET == 2000
    assert proposal.LEG_BATCH == 200


def test_proposal_answers_are_small(app: FastAPI, on: TestClient) -> None:
    set_flags(app, "calculation_provenance")
    headers = auth_headers(on, "small@example.test")
    connect_and_import(on, headers)
    for params in ({}, {"provenance": "true"}):
        answer = on.post(PROPOSAL, json={"source": "bets"}, params=params, headers=headers)
        assert answer.status_code == 200
        assert len(answer.content) < 4096, len(answer.content)
    stakes = on.post(
        PROPOSAL, json={"source": "bets"}, params={"provenance": "true"}, headers=headers
    ).json()["unit_size"]["provenance"]["inputs"]["stakes"]
    assert stakes == FIXTURE_STAKES


def test_the_lexicon_folds_slip_lines_as_check_my_bet_does(app: FastAPI) -> None:
    lexicon = lexicon_of(app.state.provider)
    hits = lexicon.team_hits(fold_with_map("FROSTHOLM   glaciers \u22121.5"))
    assert [sorted(h.team_ids) for h in hits] == [["team_nhl_frh"]]


def test_sync_answer_matches_the_literal(on: TestClient) -> None:
    headers = auth_headers(on, "literal@example.test")
    connect_and_import(on, headers)
    assert on.post(PROPOSAL, json={"source": "bets"}, headers=headers).json() == SYNC_PROPOSAL
