"""P0.5 "Done when each has ... a fixture provider": each synthetic fixture answers as
the design says, from the synthetic schedule and the test clock only (no wall clock, no
sleep, no network)."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, get_args

from pydantic import BaseModel

from oddvex_api.archive.capture import StatusKind, StatusRecord, StatusValue, capture_status
from oddvex_api.archive.service import archived_status
from oddvex_api.providers import SyntheticProvider
from oddvex_api.providers.feeds import (
    DataFeeds,
    LineupKind,
    LineupValue,
    StateMarketEntry,
    common,
    fixture,
    registry,
)
from oddvex_api.quant import american_to_decimal, no_vig

from .archive_support import ArchiveEnv, archive_env
from .conftest import FROZEN_NOW
from .fakes import ControlledProvider
from .test_notification_copy import BANNED_PHRASES
from .test_provider_synthetic import REAL_NAMES

__all__ = ["archive_env"]

TODAY = FROZEN_NOW.date()
#: NBA, 18:00 to 20:30 on 2026-03-14: live at FROZEN_NOW (19:30).
LIVE_NBA = "evt_nba_20260314_3"
#: NBA, 00:00 to 02:30 on 2026-03-14: final at FROZEN_NOW.
FINAL_NBA = "evt_nba_20260314_0"
#: NBA at 06:00 tomorrow: upcoming.
NEXT_NBA = "evt_nba_20260315_1"
#: NHL at 21:00 today: upcoming.
NEXT_NHL = "evt_nhl_20260314_3"
#: Soccer at 22:00 today: upcoming, with a weather report.
NEXT_SOCCER = "evt_soccer_20260314_3"
#: Real exchange, prediction-market and regulator names that must not appear.
REAL_EXCHANGE_NAMES = (
    "kalshi", "polymarket", "predictit", "crypto.com", "robinhood", "novig", "prophetx",
    "sporttrade", "betfair", "smarkets", "matchbook", "nadex", "cftc", "interactive brokers",
    "forecastex", "division of gaming enforcement", "gaming control board",
    "gaming commission", "lottery",
)  # fmt: skip
MORE_BANNED = ("can't lose", "cant lose", "win either way")


def feeds(sports: SyntheticProvider) -> DataFeeds:
    """The fixture feeds as the registry hands them out (inside their guards)."""
    return DataFeeds(**{k.name: k.guard(k.fixture(sports)) for k in registry.FEED_KINDS})


def at(moment: datetime) -> SyntheticProvider:
    return SyntheticProvider(seed=20260101, clock=lambda: moment)


def midnight(days_ago: int) -> datetime:
    return datetime.combine(
        TODAY - timedelta(days=days_ago), datetime.min.time(), FROZEN_NOW.tzinfo
    )


# ------------------------------------------------------------ venue status
def test_venue_matrix_has_102_pairs_and_97_unknown() -> None:
    venue = feeds(at(FROZEN_NOW)).venue_status
    assert venue.list_venue_keys() == ["quillmark", "fernhollow"]
    matrix = venue.status_matrix()
    assert len(matrix) == 102
    known = {(r.venue_key, r.state): r.status for r in matrix if r.is_known}
    assert known == {
        ("quillmark", "NJ"): "available",
        ("quillmark", "CO"): "restricted",
        ("quillmark", "NY"): "under_order",
        ("fernhollow", "NJ"): "available",
        ("fernhollow", "CO"): "available",
    }
    assert sum(not r.is_known for r in matrix) == 97
    assert {(r.venue_key, r.state) for r in matrix if r.permitted} == {
        ("quillmark", "NJ"),
        ("fernhollow", "NJ"),
        ("fernhollow", "CO"),
    }
    order = venue.get_status("quillmark", "ny")
    assert (order.source, order.source_ref, order.as_of) == (
        "Synthetic Gaming Board C (fixture)",
        "SYN-NY-ORDER 7",
        midnight(120),
    )
    # A state the registry does not list is unknown, not available (hard rule 6).
    for state in ("TX", "MA", "DC"):
        answer = venue.get_status("fernhollow", state)
        assert (answer.status, answer.permitted, answer.state) == ("unknown", False, state)


# ----------------------------------------------------------- state catalog
def test_state_catalog_fixture() -> None:
    sports = at(FROZEN_NOW)
    catalog = feeds(sports).state_catalog
    pairs = [
        (league.key, market)
        for league in sports.list_leagues()
        for market in (*league.markets, *league.prop_markets)
    ]
    assert len(pairs) == 26
    assert catalog.list_states() == ["NJ", "CO", "NY"]
    rows = {state: catalog.list_markets(state) for state in ("NJ", "CO", "NY")}
    assert {state: len(found) for state, found in rows.items()} == {"NJ": 26, "CO": 26, "NY": 21}
    not_approved = {
        state: {(r.league, r.market) for r in found if r.status == "not_approved"}
        for state, found in rows.items()
    }
    assert not_approved == {
        "NJ": {("soccer", "shots")},
        "CO": {("nba", "threes")},
        "NY": {("nfl", "passing_yards"), ("nfl", "rushing_yards"), ("nfl", "receptions")},
    }
    assert not any(r.league == "mlb" for r in rows["NY"])

    banned = catalog.get_market_status("CO", "nba", "threes")
    assert (banned.status, banned.permitted, banned.is_known) == ("not_approved", False, True)
    assert banned.source == banned.regulator == "Synthetic Gaming Board B (fixture)"
    assert banned.as_of == midnight(45)
    assert banned.effective_from == TODAY - timedelta(days=200)
    assert banned.source_ref is not None and banned.source_ref.startswith("SYN-CO-CATALOG item ")
    approved = catalog.get_market_status("NJ", "nba", "points")
    assert (approved.status, approved.permitted) == ("approved", True)
    # Not listed in a listed state, and every unlisted state: unknown.
    for state, league, market in (
        ("NY", "mlb", "hits"),
        ("TX", "nba", "threes"),
        ("MA", "nba", "points"),
    ):
        answer = catalog.get_market_status(state, league, market)
        assert (answer.status, answer.permitted, answer.state) == ("unknown", False, state)
        assert answer.source is None and answer.as_of is None
    # Ages: one catalog checked 3 days ago, one 45 days ago and one more than 90 days ago.
    assert {state: found[0].as_of for state, found in rows.items()} == {
        "NJ": midnight(3),
        "CO": midnight(45),
        "NY": midnight(120),
    }

    books = {
        (state, book): catalog.get_book_status(state, book).status
        for state in ("NJ", "CO", "NY", "TX")
        for book in ("northline", "cardinal", "summit", "blueharbor", "kestrel", "oldmill")
    }
    assert {key: status for key, status in books.items() if status != "unknown"} == {
        ("NJ", "northline"): "licensed",
        ("NJ", "cardinal"): "licensed",
        ("NJ", "summit"): "licensed",
        ("NJ", "kestrel"): "not_licensed",
        ("CO", "northline"): "licensed",
        ("CO", "kestrel"): "licensed",
        ("CO", "cardinal"): "not_licensed",
        ("NY", "northline"): "licensed",
        ("NY", "summit"): "licensed",
    }


def test_a_known_status_is_the_one_in_force_when_fetched() -> None:
    """A coming approval is not reported as in force (hard rule 6)."""
    for state in ("NJ", "CO", "NY"):
        for row in feeds(at(FROZEN_NOW)).state_catalog.list_markets(state):
            assert row.effective_from is not None and row.effective_from <= row.fetched_at.date()
    assert isinstance(StateMarketEntry.unknown("x", FROZEN_NOW), StateMarketEntry)


# -------------------------------------------------------------- house rules
def test_house_rules_fixture_history_and_state_override() -> None:
    rules = feeds(at(FROZEN_NOW)).house_rules
    assert len(fixture.RULES) == 28
    today = rules.list_rules("northline", "nba", "points")
    assert [(r.topic, r.treatment, r.state) for r in today] == [
        ("player_did_not_play", "void", None),
        ("player_left_early", "action", None),
        ("overtime", "included", None),
    ]
    assert today[1].rule_id == "fix:rule:northline:nba:points:player_left_early:all:v2"
    assert all(r.verification == "verified" and r.as_of == midnight(3) for r in today)
    assert all(r.source == "Northline house rules (synthetic)" for r in today)
    assert all(r.effective_from == TODAY - timedelta(days=200) for r in today)
    # In NJ the state's own row replaces the general row of its topic.
    in_nj = rules.list_rules("northline", "nba", "points", "nj")
    assert [(r.topic, r.treatment, r.state) for r in in_nj] == [
        ("player_did_not_play", "void", None),
        ("player_left_early", "void", "NJ"),
        ("overtime", "included", None),
    ]
    # Other states get the general rows.
    assert rules.list_rules("northline", "nba", "points", "CO") == today
    # History: 300 days ago only the superseded version was in force.
    past = rules.list_rules("northline", "nba", "points", None, TODAY - timedelta(days=300))
    assert [(r.topic, r.treatment, r.rule_id) for r in past] == [
        ("player_left_early", "void", "fix:rule:northline:nba:points:player_left_early:all:v1")
    ]
    assert past[0].effective_to == TODAY - timedelta(days=200)
    assert past[0].as_of == midnight(201)
    assert rules.list_rules("northline", "nba", "points", None, TODAY - timedelta(days=600)) == []
    # The two books differ on a player who leaves early.
    cardinal = rules.list_rules("cardinal", "nba", "points")
    assert [r.treatment for r in cardinal] == ["void", "void", "included"]
    # Cardinal's threes rows are unverified; F27 labels them.
    assert {r.verification for r in rules.list_rules("cardinal", "nba", "threes")} == {"unverified"}
    soccer = rules.list_rules("cardinal", "soccer", "moneyline")
    assert [(r.topic, r.treatment, r.as_of) for r in soccer] == [
        ("regulation_time", "excluded", midnight(120))
    ]
    for book in ("summit", "blueharbor", "kestrel", "oldmill"):
        assert rules.list_rules(book, "nba", "points") == []
    assert rules.list_rules("northline", "nba", "spread") == []


# ----------------------------------------------------------------- exchange
def _expected_mid(sports: SyntheticProvider, event_id: str) -> Decimal:
    for snapshot in sports.get_odds(event_id, "moneyline"):
        if snapshot.status == "open" and snapshot.outcomes:
            prices = [american_to_decimal(o.price_american) for o in snapshot.outcomes]
            home = [o.key for o in snapshot.outcomes].index("home")
            fair = Decimal(str(no_vig(prices).fair_probabilities[home]))
            return (fair * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP) / 100
    raise AssertionError("no open book")


def test_exchange_fixture_quotes_and_fees() -> None:
    sports = at(FROZEN_NOW)
    exchange = feeds(sports).exchange
    assert [(v.key, v.name) for v in exchange.list_venues()] == [
        ("quillmark", "Quillmark Exchange"),
        ("fernhollow", "Fernhollow Markets"),
    ]
    assert [v.key for v in exchange.list_venues()] == feeds(sports).venue_status.list_venue_keys()

    upcoming = exchange.list_contracts(NEXT_NBA)
    assert [(c.contract_id, c.status, c.match) for c in upcoming] == [
        (f"fix:quillmark:{NEXT_NBA}:moneyline:home", "open", "exact"),
        (f"fix:fernhollow:{NEXT_NBA}:moneyline:home", "open", "exact"),
    ]
    home = sports.get_team(sports.get_event(NEXT_NBA).home_team_id)  # type: ignore[union-attr]
    assert upcoming[0].title == f"{home.name} win on 2026-03-15"  # type: ignore[union-attr]
    mid = _expected_mid(sports, NEXT_NBA)
    for contract in upcoming:
        quote = exchange.get_quote(contract.contract_id)
        assert quote is not None
        assert (quote.yes_bid, quote.yes_ask, quote.last_trade) == (
            mid - Decimal("0.01"),
            mid + Decimal("0.01"),
            mid,
        )
    assert exchange.list_contracts(NEXT_NBA, "fernhollow") == upcoming[1:]

    # NHL: Fernhollow settles on regulation time, an uncertain match of the moneyline.
    nhl = {c.venue_key: c for c in exchange.list_contracts(NEXT_NHL)}
    assert (nhl["quillmark"].match, nhl["fernhollow"].match) == ("exact", "uncertain")
    assert "regulation time" in (nhl["fernhollow"].resolution_note or "")
    # Live: halted, no quote. Final: settled, no quote.
    for event_id, status in ((LIVE_NBA, "halted"), (FINAL_NBA, "settled")):
        for contract in exchange.list_contracts(event_id):
            assert contract.status == status
            assert exchange.get_quote(contract.contract_id) is None
    # No contracts for other leagues, or outside the window (3 days back to 4 ahead).
    assert exchange.list_contracts(NEXT_SOCCER) == []
    for outside in ("evt_nba_20260319_0", "evt_nba_20260310_0"):
        well_formed = f"fix:quillmark:{outside}:moneyline:home"
        assert exchange.list_contracts(outside) == []
        assert exchange.get_contract(well_formed) is None
        assert exchange.get_quote(well_formed) is None
        assert exchange.get_fee_schedule(well_formed) is None
    assert exchange.list_contracts("evt_nba_20260318_3") != []

    quillmark = exchange.get_fee_schedule(upcoming[0].contract_id)
    fernhollow = exchange.get_fee_schedule(upcoming[1].contract_id)
    assert quillmark is not None and fernhollow is not None
    assert (quillmark.formula, quillmark.rate, quillmark.rounding) == (
        "rate_of_price_times_complement",
        Decimal("0.07"),
        "up_to_cent_per_order",
    )
    assert (fernhollow.formula, fernhollow.rate, fernhollow.rounding) == (
        "rate_of_profit",
        Decimal("0.10"),
        "none",
    )
    assert quillmark.effective_from == TODAY - timedelta(days=200)
    before = TODAY - timedelta(days=201)
    assert exchange.get_fee_schedule(upcoming[0].contract_id, before) is None


def test_a_quote_is_kept_within_one_and_99_cents() -> None:
    """A market where one side is all but certain: the mid stays at or above 1 cent."""
    sports = ControlledProvider()
    sports.set_odds(
        NEXT_NBA,
        "moneyline",
        [("northline", "open", 30, [("home", None, -1000000), ("away", None, 10000)])],
    )
    quote = feeds(sports).exchange.get_quote(f"fix:quillmark:{NEXT_NBA}:moneyline:home")
    assert quote is not None
    assert (quote.yes_bid, quote.yes_ask, quote.last_trade) == (
        Decimal("0.98"),
        Decimal("0.99"),
        Decimal("0.99"),
    )
    # No open book: no quote.
    sports.set_odds(
        NEXT_NBA,
        "moneyline",
        [("northline", "suspended", 30, [("home", None, -110), ("away", None, -110)])],
    )
    assert feeds(sports).exchange.get_quote(f"fix:quillmark:{NEXT_NBA}:moneyline:home") is None


# ------------------------------------------------------------------ lineups
def test_lineup_fixture_moves_from_expected_to_confirmed() -> None:
    sports = ControlledProvider()
    event = sports.get_event(NEXT_SOCCER)
    assert event is not None
    start = event.start_time
    lineups = feeds(sports).lineups
    lineup_fixture = fixture.FixtureLineups(sports)
    confirmed_at = lineup_fixture.confirmation_time(event)
    assert timedelta(minutes=30) <= start - confirmed_at <= timedelta(minutes=60)
    players = [
        p.id
        for t in (event.home_team_id, event.away_team_id)
        for p in sports.list_players(team_id=t)
    ][:8]
    injured = {p for p in players if lineup_fixture.is_injured(event.id, p)}
    assert injured, "the sample event has a player on the injury report"

    sports.current = start - timedelta(hours=24, seconds=1)
    assert lineups.list_status(NEXT_SOCCER) == []

    sports.current = start - timedelta(hours=3)
    early = {(r.player_id, r.kind): r for r in lineups.list_status(NEXT_SOCCER)}
    assert {k: (r.status, r.as_of) for k, r in early.items() if k[1] == "lineup"} == {
        (p, "lineup"): ("expected", start - timedelta(hours=24)) for p in players
    }
    assert {k for k, r in early.items() if k[1] == "injury"} == {(p, "injury") for p in injured}
    assert all(early[(p, "injury")].status == "questionable" for p in injured)
    assert early[(None, "weather")].as_of == start - timedelta(hours=6)

    # The clock moves, nothing is reported: every record is the same (the archive then
    # stores nothing new).
    sports.advance(minutes=50)
    assert {k: r.model_dump(exclude={"fetched_at"}) for k, r in early.items()} == {
        (r.player_id, r.kind): r.model_dump(exclude={"fetched_at"})
        for r in lineups.list_status(NEXT_SOCCER)
    }

    sports.current = confirmed_at
    late = {(r.player_id, r.kind): r for r in lineups.list_status(NEXT_SOCCER)}
    for p in players:
        assert late[(p, "lineup")].status == ("out" if p in injured else "confirmed")
        assert late[(p, "lineup")].as_of == confirmed_at
        # The id names the subject and kind, not the report.
        assert late[(p, "lineup")].provider_id == early[(p, "lineup")].provider_id
    assert all(late[(p, "injury")].status == "out" for p in injured)
    assert late[(None, "weather")].model_dump(exclude={"fetched_at"}) == early[
        (None, "weather")
    ].model_dump(exclude={"fetched_at"})
    assert all(r.source and "fixture" in r.source for r in late.values())


def test_lineup_fixture_never_exceeds_19_records() -> None:
    sports = at(FROZEN_NOW)
    lineups = feeds(sports).lineups
    sizes = [len(lineups.list_status(e.id)) for e in sports.list_events()]
    assert max(sizes) <= 19
    assert min(sizes) == 0 and max(sizes) >= 9


# --------------------------------------------------------------- box scores
def test_final_box_score_equals_the_game_log() -> None:
    sports = at(FROZEN_NOW)
    box = feeds(sports).box_scores.get_box_score(FINAL_NBA)
    assert box is not None and box.status == "final"
    assert box.period_text == "Final" and box.period is None and box.period_seconds_left is None
    event = sports.get_event(FINAL_NBA)
    assert event is not None and box.score == event.score
    assert len(box.players) == 8
    for line in box.players:
        log = next(e for e in sports.get_player_game_log(line.player_id) if e.event_id == FINAL_NBA)
        assert line.stats == log.stats


def test_live_stat_lines_only_grow_and_end_at_the_final_line() -> None:
    sports = ControlledProvider()
    event = sports.get_event(LIVE_NBA)
    assert event is not None
    start, end = event.start_time, event.start_time + timedelta(hours=2.5)
    sports.current = start - timedelta(minutes=1)
    assert feeds(sports).box_scores.get_box_score(LIVE_NBA) is None
    previous: dict[tuple[str, str], float] = {}
    grew = 0
    for step in range(41):
        sports.current = start + (end - start) * step / 40
        box = feeds(sports).box_scores.get_box_score(LIVE_NBA)
        assert box is not None
        assert box.status == ("final" if step == 40 else "live")
        if box.status == "live":
            assert box.period is not None and box.period_seconds_left is not None
            minutes, seconds = divmod(box.period_seconds_left, 60)
            assert box.period_text == f"Q{box.period} {minutes:02d}:{seconds:02d}"
        for line in box.players:
            final = sports.final_stat_line(line.player_id, LIVE_NBA)
            assert final is not None
            for key, value in line.stats.items():
                assert value == math.floor(value) and 0 <= value <= final[key]
                if step == 0:
                    # At the tip-off nobody has a stat yet.
                    assert value == 0, (line.player_id, key)
                before = previous.get((line.player_id, key), 0.0)
                assert value >= before, (step, line.player_id, key)
                grew += value > before
                previous[(line.player_id, key)] = value
    # The figures rise step by step through the game, not at once.
    assert grew > 60
    for (player_id, key), value in previous.items():
        final = sports.final_stat_line(player_id, LIVE_NBA)
        assert final is not None and final[key] == value


def test_live_points_of_the_reported_players_stay_within_the_team_score() -> None:
    """F18 cross-checks legs against the score: in a live NBA box score, the points of a
    team's reported players never add up to more than the team's live score. Every NBA
    game of three synthetic days, every 5 minutes of play."""
    sports = ControlledProvider()
    live = 0
    for day in (13, 14, 15):
        for slot in range(10):
            event_id = f"evt_nba_202603{day}_{slot}"
            sports.current = FROZEN_NOW
            event = sports.get_event(event_id)
            if event is None:
                continue
            for step in range(31):
                sports.current = event.start_time + timedelta(minutes=5 * step)
                box = feeds(sports).box_scores.get_box_score(event_id)
                if box is None or box.status != "live":
                    continue
                live += 1
                for team_id, score in (
                    (event.home_team_id, box.score.home),
                    (event.away_team_id, box.score.away),
                ):
                    points = sum(
                        line.stats["points"] for line in box.players if line.team_id == team_id
                    )
                    assert points <= score, (event_id, box.period_text, team_id, points, score)
    assert live > 300


def test_a_finished_event_has_the_final_line_whatever_the_clock() -> None:
    """``ControlledProvider.finish`` makes an event final before its timeline ends: the
    box score follows the event's status, and the final line does not depend on the
    clock."""
    sports = ControlledProvider()
    sports.finish(NEXT_NHL, 3, 2)
    box = feeds(sports).box_scores.get_box_score(NEXT_NHL)
    assert box is not None and box.status == "final"
    assert (box.score.home, box.score.away) == (3, 2)
    assert box.period_seconds_left is None
    for line in box.players:
        assert line.stats == sports.final_stat_line(line.player_id, NEXT_NHL)


def test_the_box_score_of_soccer_and_baseball_has_no_countdown() -> None:
    sports = at(datetime(2026, 3, 14, 23, 0, tzinfo=FROZEN_NOW.tzinfo))
    box = feeds(sports).box_scores.get_box_score(NEXT_SOCCER)
    assert box is not None and box.status == "live"
    assert box.period_text == "46'" and box.period is None and box.period_seconds_left is None


# ------------------------------------------------------------- all fixtures
def _answers(sports: SyntheticProvider) -> list[Any]:
    """Every kind of answer the fixtures give, for a spread of keys."""
    found: list[Any] = []
    f = feeds(sports)
    for event in sports.list_events():
        found += f.lineups.list_status(event.id)
        found.append(f.box_scores.get_box_score(event.id))
        for contract in f.exchange.list_contracts(event.id):
            found += [contract, f.exchange.get_quote(contract.contract_id)]
            found.append(f.exchange.get_fee_schedule(contract.contract_id))
    for book in ("northline", "cardinal"):
        for league, market in (("nba", m) for m in fixture.NBA_RULE_MARKETS):
            for state in (None, "NJ"):
                found += f.house_rules.list_rules(book, league, market, state)
        found += f.house_rules.list_rules(book, "soccer", "moneyline")
    found += f.house_rules.list_rules(
        "northline", "nba", "points", None, TODAY - timedelta(days=300)
    )
    for state in common.US_STATE_CODES:
        found += f.state_catalog.list_markets(state)
        found += [f.state_catalog.get_book_status(state, book) for book in ("northline", "kestrel")]
    found += f.exchange.list_venues()
    found += f.venue_status.status_matrix()
    return found


def _strings(value: Any) -> list[str]:
    if isinstance(value, BaseModel):
        value = value.model_dump()
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    if isinstance(value, list | tuple):
        return [s for item in value for s in _strings(item)]
    return []


def test_same_seed_and_clock_give_identical_answers() -> None:
    first, second = _answers(at(FROZEN_NOW)), _answers(at(FROZEN_NOW))
    assert len(first) > 500
    assert first == second
    other = _answers(SyntheticProvider(seed=7, clock=lambda: FROZEN_NOW))
    assert other != first


def test_every_fixture_name_is_fictional() -> None:
    answers = [a for a in _answers(at(FROZEN_NOW)) if a is not None]
    haystack = " | ".join(s for a in answers for s in _strings(a)).lower()
    for real in (*REAL_NAMES, *REAL_EXCHANGE_NAMES):
        assert real not in haystack, real
    texts = {
        text.lower()
        for a in answers
        for text in (
            getattr(a, "source", None),
            getattr(a, "detail", None),
            getattr(a, "resolution_note", None),
            getattr(a, "resolution_source", None),
            getattr(a, "title", None),
            getattr(a, "name", None),
            getattr(a, "regulator", None),
        )
        if text
    }
    assert len(texts) > 20
    for text in texts:
        for phrase in (*BANNED_PHRASES, *MORE_BANNED):
            assert phrase not in text, (phrase, text)
        assert "!" not in text
    sources = {a.source for a in answers if getattr(a, "source", None)}
    assert sources and all("synthetic" in s.lower() or "fixture" in s.lower() for s in sources)


# --------------------------------------------------------- into the archive
def test_lineup_records_go_into_the_archive(archive_env: ArchiveEnv) -> None:
    """P0.1 stores the records of the lineup feed unchanged. The sports provider is passed
    to ``capture_status``: the archive stores and reads rows under its name (the record's
    own ``provider``, ``fixture``, is not stored), so F17 must pass the same provider."""
    assert get_args(LineupKind) == get_args(StatusKind)
    assert get_args(LineupValue) == get_args(StatusValue)
    env = archive_env
    sports = env.provider
    lineups = feeds(sports).lineups
    first = lineups.list_status(NEXT_SOCCER)
    assert set(first[0].archive_values()) == set(StatusRecord.model_fields)

    def capture() -> Any:
        records = [StatusRecord(**r.archive_values()) for r in lineups.list_status(NEXT_SOCCER)]
        with env.session_factory() as db:
            run = capture_status(db, sports, env.settings, records)
            assert run is not None and run.status == "ok"
            return run.rows_written, run.rows_unchanged

    t0 = sports.current
    assert capture() == (len(first), 0)
    assert capture() == (0, len(first))
    event = sports.get_event(NEXT_SOCCER)
    assert event is not None
    sports.current = fixture.FixtureLineups(sports).confirmation_time(event) + timedelta(minutes=1)
    t1 = sports.current
    second = lineups.list_status(NEXT_SOCCER)

    def compared(records: list[Any]) -> dict[Any, Any]:
        return {
            (r.team_id, r.player_id, r.kind): (r.status, r.as_of, r.provider_id) for r in records
        }

    before, after = compared(first), compared(second)
    changed = sum(before.get(key) != value for key, value in after.items())
    assert 0 < changed < len(after)
    assert capture() == (changed, len(after) - changed)
    with env.session_factory() as db:
        then = archived_status(db, sports, env.settings, NEXT_SOCCER, t0)
        now = archived_status(db, sports, env.settings, NEXT_SOCCER, t1)
    assert {(e.team_id, e.player_id, e.kind): e.status for e in then.entries} == {
        key: value[0] for key, value in before.items()
    }
    assert {(e.team_id, e.player_id, e.kind): e.status for e in now.entries} == {
        key: value[0] for key, value in after.items()
    }
    assert {e.provider for e in now.entries} == {sports.name}
    assert {e.provider_id for e in now.entries} == {r.provider_id for r in second}


def test_fixture_tables_are_small() -> None:
    """The standing tables are a few dozen rows (section 9 of the design note)."""
    assert (len(fixture.RULES), len(fixture.VENUE_STATUSES), len(fixture.FEES)) == (28, 5, 2)
