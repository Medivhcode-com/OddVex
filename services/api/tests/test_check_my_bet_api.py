"""F01: ``POST /v1/check-my-bet`` beyond the "Done when" line: the flag, sign-in, the rate
limit, Quiet Mode, the daily cap (P0.3), validation, the image path (P0.5), the archive
path (P0.1), provenance (P0.2), the log draft, what is logged and the size of an answer.

Synthetic provider at ``FROZEN_NOW``; no wall clock, no sleep."""

from __future__ import annotations

import base64
import json
import logging
import tracemalloc
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from oddvex_api.archive.view import ArchiveView
from oddvex_api.db import ArchivedEvent, EntitlementUse, User
from oddvex_api.provenance.replay import extract, plain, reproduce, same
from oddvex_api.providers.feeds.fixture import SLIP_IMAGE_TEXTS, slip_image

from .check_my_bet_support import BY_ID, SlipEnv, build_env, set_flags
from .conftest import FROZEN_NOW, AppFactory, admin_headers, auth_headers
from .fakes import Quote, moneyline
from .suppression_support import enable_hook, make_quiet

PATH = "/v1/check-my-bet"
FEATURE = "check_my_bet.checks_per_day"
ONE_LEG = {"text": BY_ID["single-02"]["text"]}


@pytest.fixture
def env(make_app: AppFactory) -> Iterator[SlipEnv]:
    """The flag on, no archive captures (faster than the Done-when fixture)."""
    yield from build_env(make_app, archive=False)


def _rows(env: SlipEnv) -> list[tuple[str, int]]:
    with env.app.state.session_factory() as db:
        return [
            (row.feature, row.used)
            for row in db.scalars(select(EntitlementUse).order_by(EntitlementUse.feature))
        ]


def _gate(env: SlipEnv) -> None:
    set_flags(env.app, premium_gating=True)


def _user_id(env: SlipEnv, headers: dict[str, str]) -> str:
    return str(env.client.get("/v1/me", headers=headers).json()["id"])


# ----------------------------------------------------------------- the flag
def test_flag_off_is_404_before_sign_in_and_before_the_body(make_app: AppFactory) -> None:
    with TestClient(make_app()) as client:
        headers = auth_headers(client)
        for kwargs in (
            {"json": ONE_LEG},
            {"json": ONE_LEG, "headers": headers},
            {"json": {"nonsense": 1}},
            {"json": ONE_LEG, "headers": headers, "params": {"provenance": "true"}},
        ):
            response = client.post(PATH, **kwargs)  # type: ignore[arg-type]
            assert response.status_code == 404, response.text
            assert response.json()["error"]["code"] == "feature_disabled"
        # A body that is not JSON at all is refused before any dependency runs, as on every
        # route (FastAPI decodes it first): the one documented difference from the missing
        # route, which answered 404 (docs/features/f01.md, "The flag").
        response = client.post(
            PATH, content=b"not json", headers={"content-type": "application/json"}
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
        # Nothing else changed: the flags document lists it as off.
        assert client.get("/v1/flags").json()["flags"]["check_my_bet"] is False


def test_signed_out_is_401(env: SlipEnv) -> None:
    response = env.client.post(PATH, json=ONE_LEG)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_with_the_flag_on_a_forged_token_and_a_suspended_account_are_401(
    make_app: AppFactory,
) -> None:
    """The flag-on half of the route sweeps in ``test_security.py`` and
    ``test_api_review_followups.py``, which see the route while its flag is off."""
    for env in build_env(make_app, archive=False, admin_emails="boss@example.test"):
        forged = env.client.post(PATH, json=ONE_LEG, headers={"Authorization": "Bearer x.y.z"})
        assert forged.status_code == 401
        admin = admin_headers(env.client, "boss@example.test")
        user_id = _user_id(env, env.headers)
        suspended = env.client.post(
            f"/v1/admin/users/{user_id}/suspend", json={"reason": "review"}, headers=admin
        )
        assert suspended.status_code == 200, suspended.text
        response = env.client.post(PATH, json=ONE_LEG, headers=env.headers)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "account_suspended"
        assert _rows(env) == []


def test_the_rate_limit_answers_429(make_app: AppFactory) -> None:
    for env in build_env(
        make_app, archive=False, rate_limit_enabled=True, rate_limit_check_my_bet_per_minute=2
    ):
        codes = [env.post(BY_ID["single-02"]).status_code for _ in range(3)]
        assert codes == [200, 200, 429]


# --------------------------------------------------------------- Quiet Mode
def test_quiet_mode_is_409_before_anything_is_read_or_counted(env: SlipEnv) -> None:
    _gate(env)
    enable_hook(env.app)
    make_quiet(env.app, _user_id(env, env.headers), "quiet_user", FROZEN_NOW)
    env.provider.odds_reads.clear()
    response = env.post(BY_ID["parlay-01"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "suppressed"
    assert not env.provider.odds_reads
    assert _rows(env) == []


# ---------------------------------------------------------------- the daily cap
def test_free_users_have_five_checks_a_day_counted_only_after_a_good_answer(
    env: SlipEnv,
) -> None:
    _gate(env)
    # Refused requests take no use: validation, an unknown book, a slip with no leg.
    assert env.client.post(PATH, json={}, headers=env.headers).status_code == 422
    assert env.post(BY_ID["single-02"], books="nosuchbook").status_code == 422
    assert env.post({"text": "hello there"}).status_code == 422
    assert _rows(env) == []
    for n in range(1, 6):
        assert env.post(BY_ID["single-02"]).status_code == 200
        assert _rows(env) == [(FEATURE, n)]
    env.provider.odds_reads.clear()
    refused = env.post(BY_ID["single-02"])
    assert refused.status_code == 403
    error = refused.json()["error"]
    assert error["code"] == "allowance_reached"
    assert error["details"] == {
        "feature": FEATURE,
        "limit": 5,
        "required_plan": "premium",
        "resets_at": "2026-03-15T00:00:00Z",
    }
    # The refusal is decided before any work.
    assert not env.provider.odds_reads
    assert _rows(env) == [(FEATURE, 5)]
    # The next UTC day starts again, in the same row.
    env.provider.current = FROZEN_NOW + timedelta(hours=5)
    assert env.post(BY_ID["single-02"]).status_code == 200
    assert _rows(env) == [(FEATURE, 1)]


def test_premium_and_preview_write_no_row(env: SlipEnv) -> None:
    for _ in range(7):
        assert env.post(BY_ID["single-02"]).status_code == 200
    assert _rows(env) == []  # gating off: the preview is unlimited and uncounted
    _gate(env)
    with env.app.state.session_factory() as db:
        user = db.get(User, _user_id(env, env.headers))
        assert user is not None
        user.plan = "premium"
        db.commit()
    for _ in range(7):
        assert env.post(BY_ID["single-02"]).status_code == 200
    assert _rows(env) == []


def test_a_busy_archive_is_503_and_takes_no_use(
    make_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    for env in build_env(make_app):
        _gate(env)
        monkeypatch.setattr(ArchiveView, "settled", lambda self: False)
        response = env.post(BY_ID["archive-01"])
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        assert response.json()["error"]["code"] == "archive_busy"
        assert _rows(env) == []


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": ""},
        {"text": "x" * 4001},
        {"text": "Sunhaven Skylarks ML -119\x00"},
        {"text": "Sunhaven Skylarks ML -119‮"},
        {"text": "a", "image": {"media_type": "image/png", "data_base64": "AAAA"}},
        {"text": "a", "extra": True},
        {"text": "a", "placed_at": "2026-03-14T19:00:00"},
        {"image": {"media_type": "image/gif", "data_base64": "AAAA"}},
    ],
)
def test_bad_bodies_are_422(env: SlipEnv, body: dict[str, Any]) -> None:
    response = env.client.post(PATH, json=body, headers=env.headers)
    assert response.status_code == 422, response.text


def test_placed_at_in_the_future_is_refused_and_an_offset_is_read_as_utc(env: SlipEnv) -> None:
    ahead = (FROZEN_NOW + timedelta(minutes=5)).isoformat()
    refused = env.post({"text": ONE_LEG["text"], "placed_at": ahead})
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "placed_at_in_future"
    shifted = env.post({"text": ONE_LEG["text"], "placed_at": "2026-03-14T20:00:00+02:00"})
    assert shifted.status_code == 200
    assert shifted.json()["priced_as_of"] == "2026-03-14T18:00:00Z"


def test_placed_at_while_the_archive_is_off_prices_nothing(env: SlipEnv) -> None:
    env.provider.odds_reads.clear()
    body = env.post(BY_ID["archive-01"]).json()
    assert body["pricing"] == "archive"
    assert {leg["reason"] for leg in body["legs"]} == {"archive_unavailable"}
    assert all(leg["fair"] is None for leg in body["legs"])
    assert not env.provider.odds_reads


def test_the_callers_books_keep_their_order(env: SlipEnv) -> None:
    body = env.post(BY_ID["single-02"], books="summit,northline").json()
    assert (body["books"], body["books_source"]) == (["summit", "northline"], "query")
    leg = body["legs"][0]
    assert leg["best_at_your_books"]["sportsbook"]["key"] in ("summit", "northline")


# ------------------------------------------------------------------- images
def _image(n: int, media_type: str = "image/png") -> dict[str, Any]:
    data = base64.b64encode(slip_image(n)).decode()
    return {"image": {"media_type": media_type, "data_base64": data}}


def test_an_image_is_read_by_the_feed_and_parsed_like_text(env: SlipEnv) -> None:
    # The feeds flag off: the reader knows nothing.
    off = env.client.post(PATH, json=_image(1), headers=env.headers)
    assert off.status_code == 422 and off.json()["error"]["code"] == "slip_not_read"
    set_flags(env.app, data_feeds=True)
    for n, slip_id in ((1, "single-01"), (2, "parlay-02"), (3, "same_game-01")):
        assert "\n".join(SLIP_IMAGE_TEXTS[n]) == BY_ID[slip_id]["text"]
        read = env.client.post(PATH, json=_image(n), headers=env.headers)
        assert read.status_code == 200, read.text
        typed = env.post(BY_ID[slip_id]).json()
        body = read.json()
        assert (body["source"], body["recognized_text"]) == ("image", BY_ID[slip_id]["text"])
        assert body["legs"] == typed["legs"] and body["combined"] == typed["combined"]
    unknown = env.client.post(PATH, json=_image(9), headers=env.headers)
    assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "slip_not_read"
    for bad in (
        {"image": {"media_type": "image/png", "data_base64": "@@@@"}},
        _image(1, "image/jpeg"),
        {"image": {"media_type": "image/png", "data_base64": base64.b64encode(b"x").decode()}},
    ):
        response = env.client.post(PATH, json=bad, headers=env.headers)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "image_not_accepted"


# ---------------------------------------------------------------- provenance
def test_provenance_is_404_while_its_flag_is_off(env: SlipEnv) -> None:
    response = env.post(BY_ID["parlay-01"], provenance="true")
    assert response.status_code == 404, response.text
    assert env.post(BY_ID["parlay-01"], provenance="false").status_code == 200


def test_every_number_reproduces_and_archive_answers_are_as_of_placed_at(
    make_app: AppFactory,
) -> None:
    for env in build_env(make_app):
        set_flags(env.app, calculation_provenance=True)
        checked = 0
        for slip_id in ("parlay-01", "parlay-03", "single-04", "archive-01", "parlay-07"):
            slip = BY_ID[slip_id]
            body = env.post(slip, provenance="true").json()
            plain_body = env.post(slip).json()
            carriers = [*body["legs"], *([body["combined"]] if body["combined"] else [])]
            for carrier in carriers:
                prov = json.loads(json.dumps(carrier.pop("provenance")))
                if slip.get("placed_at"):
                    assert prov["as_of"] == slip["placed_at"], slip_id
                else:
                    assert prov["as_of"] == "2026-03-14T19:30:00Z"
                for path, value in reproduce(prov).items():
                    assert same(value, extract(plain(carrier), path)), (slip_id, path)
                    checked += 1
            # The number served is the number explained.
            assert _without_provenance(body) == _without_provenance(plain_body), slip_id
        assert checked > 50


def test_an_archive_priced_leg_reads_only_the_archive(make_app: AppFactory) -> None:
    """A leg priced as of ``placed_at`` takes its quotes from the archive alone: no quote is
    read from the provider, and a different current price changes nothing in it."""
    leg_text = BY_ID["archive-01"]["text"].splitlines()[0]
    placed = {"text": leg_text, "placed_at": BY_ID["archive-01"]["placed_at"]}
    for env in build_env(make_app):
        env.provider.odds_reads.clear()
        before = env.post(placed).json()["legs"][0]
        assert before["status"] == "priced", before
        assert dict(env.provider.odds_reads) == {}
        event_id = before["match"]["event_id"]
        fresh = [(b, "open", 10, [("home", None, -400), ("away", None, 320)]) for b in BOOKS]
        env.provider.set_odds(event_id, "moneyline", fresh)
        now = env.post({"text": leg_text}).json()["legs"][0]
        assert now["status"] == "priced" and now["fair"] != before["fair"], now
        env.provider.odds_reads.clear()
        after = env.post(placed).json()["legs"][0]
        assert dict(env.provider.odds_reads) == {}
        assert (after["fair"], after["best_overall"], after["cost_per_100"]) == (
            before["fair"],
            before["best_overall"],
            before["cost_per_100"],
        )
        assert after["captured_at"] is not None and after["as_of"] == before["as_of"]


BOOKS = ("northline", "cardinal", "summit", "kestrel")


def test_the_combined_price_states_its_fewest_books_and_its_time(env: SlipEnv) -> None:
    """Hard rule 2 for the parlay's fair price: it carries the fewest sportsbooks behind any
    leg's fair price and the time it is as of, both from ``check.slip``. On the current
    board that time is the instant every leg is priced as of."""
    slip = BY_ID["parlay-01"]
    second = env.post(slip).json()["legs"][1]["match"]
    # The second leg's market quoted by exactly three books: the fewest of the slip.
    three: list[Quote] = [(b, "open", 10, moneyline(-125, 105)) for b in BOOKS[:3]]
    env.provider.set_odds(second["event_id"], second["market"], three)
    body = env.post(slip).json()
    legs, combined = body["legs"], body["combined"]
    assert combined["status"] == "priced", combined
    books = [leg["fair"]["books_used"] for leg in legs]
    assert books[1] == 3 and books[0] > 3, books
    assert combined["fair"]["min_books_used"] == min(books) == 3
    assert combined["legs_counted"] == len(legs) == 2
    assert all(leg["captured_at"] is None for leg in legs)
    assert {leg["as_of"] for leg in legs} == {body["priced_as_of"]}
    assert combined["fair"]["as_of"] == body["priced_as_of"] == "2026-03-14T19:30:00Z"


#: The game of the first leg of the archive parlay below, and the capture it is moved from.
FIRST_LEG_EVENT = "evt_nhl_20260314_3"
CAPTURE_AT_1912 = FROZEN_NOW - timedelta(seconds=1080)


def test_an_archive_priced_parlay_is_as_of_its_oldest_capture(make_app: AppFactory) -> None:
    """On the archive path the combined price is as of the oldest ``captured_at`` of its
    legs (what each leg's caption shows), not the placement time, and both new values are
    reproduced from its provenance.

    One capture covers every leg, so the legs' ``captured_at`` are normally equal. A copy
    of the first leg's event row is added 40 s later (still before ``placed_at``), as a
    capture committing between two reads of one answer can leave it (``archive/view.py``,
    ``coverage_at``), so that the oldest and the newest differ and the first leg is the
    newer: neither "the newest" nor "the first leg's" passes."""
    text = (
        BY_ID["archive-01"]["text"].splitlines()[0]
        + "\nSunhaven Skylarks ML -119 (vs Marrow Point Beacons)"
    )
    slip = {"text": text, "placed_at": BY_ID["archive-01"]["placed_at"]}
    later = CAPTURE_AT_1912 + timedelta(seconds=40)
    for env in build_env(make_app):
        with env.app.state.session_factory() as db:
            row = db.scalars(
                select(ArchivedEvent).where(
                    ArchivedEvent.event_id == FIRST_LEG_EVENT,
                    ArchivedEvent.captured_at == CAPTURE_AT_1912,
                )
            ).one()
            columns = [c.key for c in ArchivedEvent.__table__.columns if c.key != "id"]
            copy = {key: getattr(row, key) for key in columns}
            db.add(ArchivedEvent(**{**copy, "captured_at": later}))
            db.commit()
        set_flags(env.app, calculation_provenance=True)
        env.provider.odds_reads.clear()
        body = env.post(slip, provenance="true").json()
        assert dict(env.provider.odds_reads) == {}
        legs, combined = body["legs"], body["combined"]
        assert [leg["status"] for leg in legs] == ["priced", "priced"], [
            leg["reason"] for leg in legs
        ]
        assert combined["status"] == "priced", combined
        captured = [leg["captured_at"] for leg in legs]
        assert captured == ["2026-03-14T19:12:40Z", "2026-03-14T19:12:00Z"], captured
        fair = combined["fair"]
        assert fair["as_of"] == min(captured) == "2026-03-14T19:12:00Z"
        assert fair["as_of"] != body["priced_as_of"] == slip["placed_at"]
        assert fair["min_books_used"] == min(leg["fair"]["books_used"] for leg in legs)
        prov = json.loads(json.dumps(combined.pop("provenance")))
        reproduced = reproduce(prov)
        assert reproduced["fair.as_of"] == fair["as_of"]
        assert reproduced["fair.min_books_used"] == fair["min_books_used"]


def _without_provenance(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_provenance(v) for k, v in value.items() if k != "provenance"}
    if isinstance(value, list):
        return [_without_provenance(item) for item in value]
    return value


# ------------------------------------------------------------- the log draft
def test_the_log_draft_is_a_bet_the_tracker_accepts(env: SlipEnv) -> None:
    body = env.post(BY_ID["parlay-02"]).json()
    draft = body["log_draft"]
    assert draft is not None and body["log_draft_missing"] == []
    assert (draft["bet_type"], draft["stake"], draft["sportsbook"]) == ("parlay", 10.0, "Northline")
    created = env.client.post("/v1/bets", json=draft, headers=env.headers)
    assert created.status_code == 201, created.text
    assert len(created.json()["legs"]) == 2
    # Without a stake the draft says what is missing.
    single = env.post(BY_ID["single-02"]).json()
    assert set(single["log_draft_missing"]) == {"stake", "sportsbook"}


@pytest.mark.parametrize(
    "line",
    [
        "Castlereach United vs Dunhallow Town Draw No Bet -150",
        "Castlereach United or Draw -250 (vs Dunhallow Town)",
        "Frostholm Glaciers to win in overtime +450 (vs Stonewick Gantries)",
        "Frostholm Glaciers regulation win +130 (vs Stonewick Gantries)",
        "Castlereach United win to nil +400 (vs Dunhallow Town)",
        "Castlereach United win both halves +600 (vs Dunhallow Town)",
        "Castlereach United/Dunhallow Town Over 2.5 corners -110",
        "Castlereach United to qualify -250 (vs Dunhallow Town)",
        # F01 review, round 2.
        "Brightwater Rovers ML +150 vs Dunhallow Town draw",
        "Brightwater Rovers +150 (vs Dunhallow Town) draw",
        "Brightwater Rovers -110 vs Dunhallow Town tie",
        "Castlereach United vs Dunhallow Town Draw/Draw +425",
        "Castlereach United vs Dunhallow Town Draw Draw +425",
        "Castlereach United/Draw (vs Dunhallow Town) +105",
        "Brightwater Rovers Over 2.5 -107 (vs Dunhallow Town)",
        # F01 review, round 3: the double-chance shape with the draw word joined by "-" or
        # "/", or standing between the teams ("/" lost), was priced and drafted as the Draw.
        "Castlereach United-Draw vs Dunhallow Town +105",
        "Castlereach United Draw vs Dunhallow Town +105",
        "Castlereach United/Draw vs Dunhallow Town +105",
        # F01 final review of round 3: a spaced "/" next to the draw word (the usual way to
        # write the double chance "Town or Draw") was priced and drafted as the Draw.
        "Castlereach United vs Dunhallow Town / Draw +105",
        "Castlereach United vs Dunhallow Town/ Draw +105",
        "Castlereach United vs Dunhallow Town /Draw +105",
        "Draw / Castlereach United vs Dunhallow Town +105",
        "Draw/ Castlereach United vs Dunhallow Town +105",
        "Draw /Castlereach United vs Dunhallow Town +105",
        # Its final check: a "|" in place of the "/", and a "/" with a dash after it.
        "Castlereach United vs Dunhallow Town | Draw +105",
        "Draw | Castlereach United vs Dunhallow Town +105",
        "Castlereach United vs Dunhallow Town / - Draw +105",
    ],
)
def test_a_special_market_is_not_priced_or_logged_as_the_main_market(
    env: SlipEnv, line: str
) -> None:
    """Through the route: a line that is not the main market is not priced, reads no quote,
    and its log draft leg is the user's own text (market ``other``), never a structured,
    gradeable main-market selection."""
    env.provider.odds_reads.clear()
    body = env.post({"text": f"{line}\nStake $10\nBook: Northline"}).json()
    (leg,) = body["legs"]
    assert (leg["status"], leg["match"], leg["fair"], leg["cost_per_100"]) == (
        "cannot_price",
        None,
        None,
        None,
    )
    assert leg["reason"] in ("market_not_supported", "unparsed")
    assert dict(env.provider.odds_reads) == {}
    draft = body["log_draft"]
    if draft is not None:
        (draft_leg,) = draft["legs"]
        assert draft_leg["market"] == "other" and draft_leg["event_id"] is None
        assert draft_leg["outcome_key"] is None and draft_leg["selection"] == line


@pytest.mark.parametrize(
    "line",
    [
        "Castlereach United vs Dunhallow Town - Draw +240",
        "Castlereach United vs Dunhallow Town Draw +240",
        "Draw +240 Castlereach United vs Dunhallow Town",
        "Castlereach United/Dunhallow Town draw +240",
    ],
)
def test_the_draw_written_plainly_is_still_priced_and_logged(env: SlipEnv, line: str) -> None:
    """F01 review, round 3: the rules that refuse the double-chance shape leave the plain
    draw alone, written after both teams, before them, or after a spaced dash."""
    body = env.post({"text": f"{line}\nStake $10\nBook: Northline"}).json()
    (leg,) = body["legs"]
    assert (leg["status"], leg["reason"]) == ("priced", None)
    assert (leg["match"]["market"], leg["match"]["selection"]) == ("moneyline", "Draw")
    assert leg["cost_per_100"] is not None
    draft = body["log_draft"]
    assert draft is not None and body["log_draft_missing"] == []
    (draft_leg,) = draft["legs"]
    assert (draft_leg["market"], draft_leg["outcome_key"], draft_leg["odds"]) == (
        "moneyline",
        "draw",
        "+240",
    )


STRAIGHT = "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)"


@pytest.mark.parametrize(
    "text",
    [
        # The round-3 repro: the receipt's "Odds" line was read as a parlay total, so the
        # straight bet answered ``legs_differ`` and could not be logged.
        f"{STRAIGHT}\nOdds: -119\nStake $10\nBook: Northline",
        f"{STRAIGHT}\nTotal odds -119\nStake $10\nBook: Northline",
        f"Odds -119\n{STRAIGHT}\nStake $10\nBook: Northline",
    ],
)
def test_an_odds_line_on_a_straight_bet_is_its_price_not_a_parlay(env: SlipEnv, text: str) -> None:
    body = env.post({"text": text}).json()
    (leg,) = body["legs"]
    assert (leg["status"], leg["text"]) == ("priced", STRAIGHT)
    assert body["combined"] is None and body["ignored_lines"] == []
    draft = body["log_draft"]
    assert draft is not None and body["log_draft_missing"] == []
    assert (draft["bet_type"], draft["stake"], draft["sportsbook"]) == (
        "straight",
        10.0,
        "Northline",
    )
    assert [item["odds"] for item in draft["legs"]] == ["-119"]


def test_an_odds_line_at_another_price_withholds_the_straight_bet_honestly(
    env: SlipEnv,
) -> None:
    """An "Odds" line that is not the one leg's price may be a parlay total with legs lost:
    the line is answered ``cannot price`` like any line OddVex cannot place, and nothing is
    combined or drafted; it is never called ``legs_differ``."""
    body = env.post({"text": f"{STRAIGHT}\nOdds: +250\nStake $10\nBook: Northline"}).json()
    assert [leg["text"] for leg in body["legs"]] == [STRAIGHT, "Odds: +250"]
    assert all(leg["status"] == "cannot_price" for leg in body["legs"])
    assert body["legs"][1]["reason_text"]
    assert (body["combined"]["status"], body["combined"]["reason"]) == (
        "cannot_price",
        "leg_cannot_price",
    )
    assert body["log_draft"] is None and "all_legs" not in body["log_draft_missing"]


UNPRICED_STRAIGHT = "Sunhaven Skylarks ML (vs Marrow Point Beacons)"


@pytest.mark.parametrize(
    ("text", "line"),
    [
        # The repro of the final check of round 3: the line was put among the slip's
        # totals, which a single leg never shows, so the answer said the slip had no price
        # while the "Odds" line was neither a leg nor listed.
        (f"{UNPRICED_STRAIGHT}\nOdds: -119\nStake $10\nBook: Northline", "Odds: -119"),
        (f"Total odds -119\n{UNPRICED_STRAIGHT}\nStake $10\nBook: Northline", "Total odds -119"),
    ],
)
def test_an_odds_line_beside_a_leg_without_a_price_is_shown_and_used_for_nothing(
    env: SlipEnv, text: str, line: str
) -> None:
    """The line may be the leg's price or a parlay's total with legs lost, so it is listed
    among the lines not read as legs and its price is used for nothing: the leg keeps its
    fair price but has no offered price and no cost, and nothing is drafted."""
    body = env.post({"text": text}).json()
    (leg,) = body["legs"]
    assert (leg["status"], leg["text"]) == ("priced", UNPRICED_STRAIGHT)
    assert leg["fair"] is not None
    assert leg["offered"] is None and leg["cost_per_100"] is None
    assert body["combined"] is None and body["ignored_lines"] == [line]
    assert body["log_draft"] is None and body["log_draft_missing"] == ["leg_prices"]


@pytest.mark.parametrize(
    "lines",
    [
        "Stake $10\nPotential winnings $18.40",
        "Total wager: $10.00\nEst. payout $28.40",
        "Total stake $10\nWinnings $18.40\nTotal return $28.40",
        "Wager $10\nEstimated payout: $18.40",
    ],
)
def test_stake_and_payout_lines_of_a_receipt_leave_a_straight_bet_priced(
    env: SlipEnv, lines: str
) -> None:
    """F01 review, round 3: a receipt's payout line was kept as a leg that names no team,
    so even a straight bet was left wholly unpriced (``same_game_unknown``) with no draft."""
    body = env.post({"text": f"{STRAIGHT}\n{lines}"}).json()
    (leg,) = body["legs"]
    assert (leg["status"], leg["reason"]) == ("priced", None)
    assert body["combined"] is None and body["stake"] == 10.0
    assert body["ignored_lines"] == lines.splitlines()[1:]
    draft = body["log_draft"]
    assert draft is not None and draft["bet_type"] == "straight" and draft["stake"] == 10.0
    assert body["log_draft_missing"] == ["sportsbook"]


def test_a_short_amount_after_a_payout_word_is_a_leg(env: SlipEnv) -> None:
    """``To win 3`` has no "$" and no cents, so it is not read as a payout line and dropped:
    it may be a short leg, and is answered like any line OddVex cannot place."""
    body = env.post({"text": f"{STRAIGHT}\nTo win 3\nStake $10"}).json()
    assert [leg["text"] for leg in body["legs"]] == [STRAIGHT, "To win 3"]
    assert body["ignored_lines"] == [] and body["log_draft"] is None


#: Slips with a line the grammar cannot read (F01 review, round 2). Before the repair each
#: such line went to ``ignored_lines``, which no client shows, and the slip was priced and
#: drafted as if the leg were not on it: a 3-leg +600 total against the fair price of 2
#: legs, or a 2-leg parlay drafted as a straight bet at the one leg's price.
DROPPED_BEFORE = [
    (
        "Brightwater Rovers/Dunhallow Town Over 2.5 -107\n"
        "Borealis Bay Starlings ML -106 (vs Snowmere Sextants)\n"
        "Kai Doe anytime goal scorer\n"
        "Parlay odds +600\nStake $10\nBook: Northline",
        "market_not_supported",
    ),
    (
        "Brightwater Rovers/Dunhallow Town Over 2.5 -107\n"
        "Borealis Bay Starlings ML -106 (vs Snowmere Sextants)\n"
        "Irnvale Anvls ML\n"
        "Stake $10\nBook: Northline\nParlay odds +600",
        "no_team_found",
    ),
    (
        "Parlay (2 legs)\n"
        "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)\n"
        "Stonewik Gantrys moneyline\n"
        "Parlay odds +170\nStake $10\nBook: Northline",
        "no_team_found",
    ),
    (
        "Sunhaven Skylarks ML (vs Marrow Point Beacons)\n"
        "Stonewick Gantries ML (vs Kettle Harbor Tinkers)\n"
        "Zed Jokic triple double\n"
        "Parlay +450",
        "no_team_found",
    ),
]


@pytest.mark.parametrize(("text", "reason"), DROPPED_BEFORE)
def test_a_line_the_grammar_cannot_read_is_a_leg_and_stops_the_slip(
    env: SlipEnv, text: str, reason: str
) -> None:
    """Done-when lines 1 to 3 together: the unread line is a leg answered ``cannot price``;
    its game cannot be worked out, so no quote is read for any other leg; there is no
    combined price and nothing to log."""
    env.provider.odds_reads.clear()
    body = env.post({"text": text}).json()
    leg_lines = [
        line for line in text.splitlines() if not line.startswith(("Parlay", "Stake", "Book"))
    ]
    assert [leg["text"] for leg in body["legs"]] == leg_lines
    *matched, unread = body["legs"]
    assert (unread["status"], unread["reason"], unread["match"]) == ("cannot_price", reason, None)
    assert unread["reason_text"]
    for leg in matched:
        assert (leg["status"], leg["reason"]) == ("cannot_price", "same_game_unknown")
        assert leg["fair"] is None and leg["cost_per_100"] is None
    assert dict(env.provider.odds_reads) == {}
    combined = body["combined"]
    assert (combined["status"], combined["reason"]) == ("cannot_price", "leg_cannot_price")
    assert combined["fair"] is None and combined["cost_per_100"] is None
    assert combined["reason_text"]
    assert body["log_draft"] is None


def test_a_future_written_like_a_payout_line_is_logged_with_its_parlay(env: SlipEnv) -> None:
    """``To win the title: ...`` is a leg, not a payout line: the 3-leg ticket is never
    priced or drafted as a 2-leg parlay. The future is drafted as the user's own text."""
    future = "To win the title: Ironvale Anvils +500"
    body = env.post(
        {
            "text": "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)\n"
            "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)\n"
            f"{future}\nStake $10\nBook: Northline"
        }
    ).json()
    assert len(body["legs"]) == 3 and body["ignored_lines"] == []
    assert (body["legs"][2]["status"], body["legs"][2]["reason"]) == (
        "cannot_price",
        "market_not_supported",
    )
    assert (body["combined"]["status"], body["combined"]["reason"]) == (
        "cannot_price",
        "leg_cannot_price",
    )
    draft = body["log_draft"]
    assert draft is not None and draft["bet_type"] == "parlay" and len(draft["legs"]) == 3
    assert draft["legs"][2] == {
        "selection": future,
        "market": "other",
        "league": None,
        "event_id": None,
        "event_label": None,
        "line": None,
        "outcome_key": None,
        "odds": "+500",
        "odds_format": "american",
    }


TWO_LEGS = (
    "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)\n"
    "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)\n"
)


@pytest.mark.parametrize(
    ("text", "legs_counted"),
    [
        # A header states 3 legs and 2 are read (a cropped screenshot).
        ("Parlay (3 legs)\n" + TWO_LEGS + "Parlay odds +600\nStake $10\nBook: Northline", 2),
        # A parlay total with only one leg read.
        (
            "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)\n"
            "Parlay odds +170\nStake $10\nBook: Northline",
            1,
        ),
        # A parlay header with only one leg read.
        ("2 leg parlay\nSunhaven Skylarks ML -119 (vs Marrow Point Beacons)\nStake $10", 1),
    ],
)
def test_legs_that_do_not_add_up_to_the_slip_are_not_combined_or_logged(
    env: SlipEnv, text: str, legs_counted: int
) -> None:
    body = env.post({"text": text}).json()
    assert all(leg["status"] == "priced" for leg in body["legs"])
    combined = body["combined"]
    assert (combined["status"], combined["reason"], combined["legs_counted"]) == (
        "cannot_price",
        "legs_differ",
        legs_counted,
    )
    assert combined["fair"] is None and combined["offered"] is None
    assert combined["cost_per_100"] is None and combined["reason_text"]
    assert body["log_draft"] is None and "all_legs" in body["log_draft_missing"]


@pytest.mark.parametrize(
    "text",
    [
        f"Parlay\n{STRAIGHT}\nTotal odds +250\nStake $10\nBook: Northline",
        f"Same Game Parlay\n{STRAIGHT}\nOdds +250\nStake $10\nBook: Northline",
        f"2-leg parlay\n{STRAIGHT}\nOdds +250\nStake $10\nBook: Northline",
        f"Parlay (2 legs)\n{STRAIGHT}\nTotal odds: +250\nStake $10\nBook: Northline",
    ],
)
def test_a_parlay_header_with_one_leg_and_an_odds_line_is_legs_differ(
    env: SlipEnv, text: str
) -> None:
    """F01 final review of round 3: on a slip whose header says it is a parlay, the total
    line was kept as a phantom leg (``no_team_found``) that left the real leg
    ``same_game_unknown`` and, under a stated count of 2, made up the count. It is the
    parlay's total: the one leg read is priced and the slip is refused as ``legs_differ``,
    with no draft."""
    body = env.post({"text": text}).json()
    (leg,) = body["legs"]
    assert (leg["text"], leg["status"], leg["reason"]) == (STRAIGHT, "priced", None)
    combined = body["combined"]
    assert (combined["status"], combined["reason"], combined["legs_counted"]) == (
        "cannot_price",
        "legs_differ",
        1,
    )
    assert combined["fair"] is None and combined["cost_per_100"] is None
    assert body["log_draft"] is None and "all_legs" in body["log_draft_missing"]


@pytest.mark.parametrize("line", ["Price: -119", "Total price -119"])
def test_a_price_line_on_a_straight_bet_is_its_price(env: SlipEnv, line: str) -> None:
    """A receipt's "Price" line beside a straight bet at its price left the bet wholly
    unpriced (the line was a leg naming no team). It is the bet's own price."""
    body = env.post({"text": f"{STRAIGHT}\n{line}\nStake $10\nBook: Northline"}).json()
    (leg,) = body["legs"]
    assert (leg["status"], leg["text"]) == ("priced", STRAIGHT)
    assert body["combined"] is None and body["log_draft"] is not None
    assert body["log_draft"]["bet_type"] == "straight"


def test_a_stated_leg_count_that_matches_changes_nothing(env: SlipEnv) -> None:
    body = env.post(
        {"text": "Parlay (2 legs)\n" + TWO_LEGS + "Parlay odds +250\nStake $10\nBook: Northline"}
    ).json()
    assert (body["combined"]["status"], body["combined"]["reason_text"]) == ("priced", None)
    assert body["log_draft"] is not None and body["log_draft_missing"] == []
    assert body["log_draft"]["odds"] == "+250"


def test_a_leg_whose_game_is_unknown_keeps_every_other_leg_unpriced(env: SlipEnv) -> None:
    """Done-when line 3 when a leg's game cannot be worked out (a player OddVex does not
    know): the matched leg could share that game, so no quote is read for it."""
    body = env.post(
        {
            "text": "Winterbourne Lodestars ML -116 (vs Frostholm Glaciers)\n"
            "Corvin Ashdale over 2.5 shots +120"
        }
    ).json()
    first, second = body["legs"]
    assert (first["status"], first["reason"]) == ("cannot_price", "same_game_unknown")
    assert first["match"] is not None and first["fair"] is None
    assert first["reason_text"]
    assert second["reason"] == "market_not_supported"
    assert dict(env.provider.odds_reads) == {}
    assert (body["combined"]["status"], body["combined"]["reason"]) == (
        "cannot_price",
        "leg_cannot_price",
    )


# ------------------------------------------------------- logs and copy
def test_logs_hold_counts_not_the_slip(env: SlipEnv, caplog: pytest.LogCaptureFixture) -> None:
    # The "oddvex" logger does not propagate (logging_config.py), so the capture handler is
    # put on the feature's logger itself.
    logger = logging.getLogger("oddvex.checkbet")
    caplog.set_level(logging.INFO, logger="oddvex.checkbet")
    logger.addHandler(caplog.handler)
    try:
        slip = BY_ID["parlay-02"]
        assert env.post(slip).status_code == 200
    finally:
        logger.removeHandler(caplog.handler)
    records = [r for r in caplog.records if r.name == "oddvex.checkbet"]
    assert records
    for record in records:
        everything = json.dumps({k: str(v) for k, v in vars(record).items()})
        for word in ("Sunhaven", "Skylarks", "Northline", "Stake"):
            assert word not in everything


def test_answers_hold_no_link(env: SlipEnv) -> None:
    for slip_id in ("single-01", "parlay-05", "uncertain-01", "unsupported-01", "noise-01"):
        response = env.post(BY_ID[slip_id])
        assert response.status_code == 200
        assert "http" not in response.text.lower(), slip_id


# ------------------------------------------------------------ size of an answer
#: Documented in docs/features/f01.md ("Bounds").
MAX_ANSWER_BYTES = 64_000
MAX_ANSWER_BYTES_WITH_PROVENANCE = 256_000
MAX_REQUEST_PEAK_BYTES = 8 * 2**20


def _longest_slip(pad: str) -> str:
    """20 legs of 199 characters, each naming two teams and a total, padded with ``pad``.
    With :data:`PAD` every leg is matched to one game and none is priced (same game), so
    every reason text and match field is as long as it gets; with :data:`WIDE_PAD` the
    text is held in four bytes a character and every leg is ``unparsed``."""
    base = "Ironvale Anvils/Port Sable Lanterns Over 229.5 -130 "
    lines = [(base + pad * 200)[:199] for _ in range(20)]
    return "\n".join(lines)


#: The widest character a leg can hold and still be matched: a symbol the grammar allows
#: (parser rule 5), three bytes in UTF-8.
PAD = "\u2022"
#: A symbol CPython stores in four bytes, as is UTF-8: the leg is ``unparsed`` (rule 5),
#: but the text is the widest the API takes.
WIDE_PAD = "\U0001f3c0"


def _longest_priced_slip(env: SlipEnv) -> str:
    """20 legs of 199 characters, each a moneyline of a different game that is priced on its
    own: the largest answer of priced legs. The games are found from the listing."""
    teams = {t.id: t.name for t in env.provider.list_teams()}
    lines = []
    for event in env.provider.list_events():
        if event.status == "final":
            continue
        line = f"{teams[event.home_team_id]} ML -110 (vs {teams[event.away_team_id]}) "
        leg = env.post({"text": line}).json()["legs"][0]
        if leg["status"] == "priced":
            lines.append((line + PAD * 200)[:199])
        if len(lines) == 20:
            break
    assert len(lines) == 20
    return "\n".join(lines)


def test_the_largest_answer_stays_within_its_bounds(make_app: AppFactory) -> None:
    for env in build_env(make_app, archive=False):
        set_flags(env.app, calculation_provenance=True)
        for pad in (PAD, WIDE_PAD):
            text = _longest_slip(pad)
            assert len(text) <= 4000
            tracemalloc.start()
            try:
                response = env.post({"text": text})
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            assert response.status_code == 200, response.text
            assert len(response.content) <= MAX_ANSWER_BYTES, len(response.content)
            assert peak <= MAX_REQUEST_PEAK_BYTES, peak
            with_prov = env.post({"text": text}, provenance="true")
            assert len(with_prov.content) <= MAX_ANSWER_BYTES_WITH_PROVENANCE
            print(
                f"longest slip padded with U+{ord(pad):04X}: {len(response.content)} B, "
                f"with provenance {len(with_prov.content)} B, peak {peak / 2**20:.2f} MiB"
            )
        reasons = {leg["reason"] for leg in env.post({"text": _longest_slip(PAD)}).json()["legs"]}
        assert reasons == {"same_game"}, reasons
        # The largest answer of priced legs: 20 priced legs of 20 games.
        long_priced = _longest_priced_slip(env)
        assert len(long_priced) <= 4000
        tracemalloc.start()
        try:
            answer = env.post({"text": long_priced}, books="northline,cardinal")
            priced_peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert answer.status_code == 200, answer.text
        assert priced_peak <= MAX_REQUEST_PEAK_BYTES, priced_peak
        legs = answer.json()["legs"]
        assert sum(leg["status"] == "priced" for leg in legs) == 20
        assert len(answer.content) <= MAX_ANSWER_BYTES, len(answer.content)
        answer_prov = env.post({"text": long_priced}, books="northline,cardinal", provenance="true")
        assert len(answer_prov.content) <= MAX_ANSWER_BYTES_WITH_PROVENANCE
        print(
            f"20 priced legs: {len(answer.content)} B, with provenance "
            f"{len(answer_prov.content)} B, peak {priced_peak / 2**20:.2f} MiB"
        )
        # The widest priced answer: three priced legs of three games, with provenance.
        priced = env.post(BY_ID["parlay-03"], provenance="true", books="northline,cardinal")
        per_leg = len(priced.content) / 3
        assert per_leg * 20 <= MAX_ANSWER_BYTES_WITH_PROVENANCE, per_leg
        print(f"priced leg with provenance {per_leg:.0f} B")


def test_a_4000_character_non_ascii_slip_is_answered(env: SlipEnv) -> None:
    line = ("Ørnene Ålesund \U0001d4e7\U0001d4e8 Ünïcødé +150 " * 7)[:199]
    text = "\n".join([line] * 20)
    text = (text + "\n" + "é" * 200)[:4000]
    assert len(text) == 4000
    response = env.post({"text": text})
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["legs"]) == 20
    assert {leg["status"] for leg in body["legs"]} == {"cannot_price"}
    assert len(response.content) <= MAX_ANSWER_BYTES
    # A count, not a gauge of the database: the user table has the one account.
    with env.app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
