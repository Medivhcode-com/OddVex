"""P0.5 "Done when each has an interface, a fixture provider ...": the six feed kinds,
their record models, the single rule for "unknown", and the guard every feed is handed
out in."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from oddvex_api.providers import Score, SyntheticProvider
from oddvex_api.providers.feeds import (
    BoxScore,
    BoxScoreProvider,
    ContractQuote,
    DataFeeds,
    ExchangeContract,
    ExchangeProvider,
    ExchangeVenue,
    FeeSchedule,
    HouseRule,
    HouseRulesProvider,
    LineupNewsProvider,
    LineupStatus,
    PlayerStatLine,
    SlipReaderProvider,
    StateBookEntry,
    StateCatalogProvider,
    StateMarketEntry,
    VenueLegalStatusProvider,
    VenueStateStatus,
    common,
    registry,
)
from oddvex_api.providers.feeds.common import (
    US_STATE_CODES,
    FeedContractError,
    FeedProvider,
    clean_key,
    normalize_state,
)
from oddvex_api.providers.synthetic import WINDOW_DAYS_BACK

from .conftest import FROZEN_NOW

KINDS = {
    "lineups": LineupNewsProvider,
    "box_scores": BoxScoreProvider,
    "house_rules": HouseRulesProvider,
    "state_catalog": StateCatalogProvider,
    "exchange": ExchangeProvider,
    "venue_status": VenueLegalStatusProvider,
    "slip_reader": SlipReaderProvider,
}
#: The public methods of each interface. A method added here is a change of the contract.
METHODS = {
    "lineups": {"list_status"},
    "box_scores": {"get_box_score"},
    "house_rules": {"list_rules"},
    "state_catalog": {"list_states", "list_markets", "get_market_status", "get_book_status"},
    "exchange": {
        "list_venues",
        "list_contracts",
        "get_contract",
        "get_quote",
        "get_fee_schedule",
    },
    "venue_status": {"list_venue_keys", "get_status", "status_matrix"},
    "slip_reader": {"read_slip"},
}
SHARED = {"now", "health"}

PROV: dict[str, Any] = {"provider": "test", "provider_id": "t:1", "fetched_at": FROZEN_NOW}
KNOWN: dict[str, Any] = {**PROV, "source": "Test source (synthetic)", "as_of": FROZEN_NOW}


def _methods(protocol: type) -> set[str]:
    return {
        name
        for name, value in vars(protocol).items()
        if not name.startswith("_") and callable(value)
    }


def _parameters(function: Any) -> list[tuple[str, Any, Any]]:
    return [
        (p.name, p.kind, p.default)
        for p in inspect.signature(function).parameters.values()
        if p.name != "self"
    ]


# ------------------------------------------------- done when: interface + fixture
def test_each_of_the_six_has_an_interface_a_fixture_and_an_unknown_provider() -> None:
    sports = SyntheticProvider(seed=20260101, clock=lambda: FROZEN_NOW)
    assert [kind.name for kind in registry.FEED_KINDS] == list(KINDS)
    assert [field.name for field in dataclasses.fields(DataFeeds)] == list(KINDS)
    for kind in registry.FEED_KINDS:
        protocol = KINDS[kind.name]
        assert kind.protocol is protocol
        assert _methods(protocol) == METHODS[kind.name], kind.name
        assert FeedProvider in protocol.__mro__
        fixture = kind.fixture(sports)
        unknown = kind.unknown()
        implementations = (fixture, unknown, kind.guard(fixture), kind.guard(unknown))
        for implementation in implementations:
            assert isinstance(implementation, protocol), (kind.name, implementation)
            for method in METHODS[kind.name] | SHARED:
                assert _parameters(getattr(implementation, method)) == _parameters(
                    getattr(protocol, method)
                ), (kind.name, type(implementation).__name__, method)
        assert (fixture.name, fixture.data_mode) == ("fixture", "synthetic")
        assert (unknown.name, unknown.data_mode) == ("none", "none")
        assert fixture.health().status == "ok" and unknown.health().status == "down"
        # The two are different classes: the unknown provider is not a fixture switched off.
        assert type(fixture) is not type(unknown)


def test_the_feeds_handed_out_are_guarded_fixtures_or_guarded_unknowns(
    make_settings: Any,
) -> None:
    sports = SyntheticProvider(seed=20260101, clock=lambda: FROZEN_NOW)
    feeds = registry._build_feeds(make_settings(), sports)
    for kind in registry.FEED_KINDS:
        handed = getattr(feeds, kind.name)
        assert type(handed) is kind.guard
        assert handed.name == "fixture"
        nothing = registry._unknown_feeds(sports)
        assert type(getattr(nothing, kind.name)) is kind.guard
        assert getattr(nothing, kind.name).name == "none"
        assert getattr(nothing, kind.name).now() == FROZEN_NOW


def test_the_exchange_interface_only_reads() -> None:
    """Hard rule 1: no method places, routes or submits anything or touches money."""
    for name in _methods(ExchangeProvider):
        assert name.startswith(("list_", "get_")) or name in SHARED, name


# ------------------------------------------------------------ unknown (rule 6)
@pytest.mark.parametrize(
    ("model", "permits"),
    [
        (StateMarketEntry, "approved"),
        (StateBookEntry, "licensed"),
        (VenueStateStatus, "available"),
    ],
)
def test_only_one_status_permits(model: Any, permits: str) -> None:
    statuses = get_args(model.model_fields["status"].annotation)
    assert "unknown" in statuses and permits in statuses
    permitted = []
    for status in statuses:
        record = model.unknown("test", FROZEN_NOW).model_copy(update={"status": status})
        assert record.is_known == (status != "unknown")
        if record.permitted:
            permitted.append(status)
    assert permitted == [permits]


def test_the_unknown_record_of_each_state_dependent_model() -> None:
    market = StateMarketEntry.unknown("test", FROZEN_NOW, state="TX", league="nba", market="threes")
    assert market.model_dump() == {
        "provider": "test",
        "provider_id": "test:unknown:market:TX:nba:threes",
        "fetched_at": FROZEN_NOW,
        "source": None,
        "source_ref": None,
        "as_of": None,
        "state": "TX",
        "league": "nba",
        "market": "threes",
        "status": "unknown",
        "regulator": None,
        "effective_from": None,
    }
    assert (market.is_known, market.permitted) == (False, False)
    book = StateBookEntry.unknown("test", FROZEN_NOW, state=None, sportsbook_key=None)
    assert (book.provider_id, book.status, book.permitted) == (
        "test:unknown:book:-:-",
        "unknown",
        False,
    )
    venue = VenueStateStatus.unknown("test", FROZEN_NOW, venue_key="quillmark", state=None)
    assert (venue.provider_id, venue.status, venue.permitted) == (
        "test:unknown:venue:quillmark:-",
        "unknown",
        False,
    )


def test_normalize_state() -> None:
    assert len(US_STATE_CODES) == 51 and len(set(US_STATE_CODES)) == 51
    assert list(US_STATE_CODES) == sorted(US_STATE_CODES)
    assert {"NJ", "CO", "NY", "DC", "TX", "MA"} <= set(US_STATE_CODES)
    assert normalize_state(" nj ") == "NJ"
    assert normalize_state("dc") == "DC"
    for bad in (None, "", " ", "ZZ", "PR", "New Jersey", "N J", "x" * 300, 7, b"NJ"):
        assert normalize_state(bad) is None, bad


def test_clean_key() -> None:
    for good in (
        "evt_nba_20260314_0",
        "northline",
        "fix:quillmark:evt_nba_20260315_1:moneyline:home",
    ):
        assert clean_key(good) == good
    assert clean_key("x" * 64) == "x" * 64
    assert clean_key("A-b.c:d_9") == "A-b.c:d_9"
    for bad in (
        "",
        " ",
        "x" * 65,
        "x" * 300,
        "has space",
        " padded ",
        "a/b",
        "naïve",
        "a\x00b",
        None,
        7,
    ):
        assert clean_key(bad) is None, bad


# ------------------------------------------------------------- bad records
def _rule(**changes: Any) -> HouseRule:
    values: dict[str, Any] = {
        **KNOWN,
        "rule_id": "t:rule:1",
        "sportsbook_key": "northline",
        "league": "nba",
        "market": "points",
        "topic": "overtime",
        "treatment": "included",
        "effective_from": date(2025, 8, 26),
        "verification": "verified",
    }
    values.update(changes)
    return HouseRule(**values)


def _market(**changes: Any) -> StateMarketEntry:
    values: dict[str, Any] = {
        **KNOWN,
        "state": "CO",
        "league": "nba",
        "market": "threes",
        "status": "not_approved",
        "effective_from": date(2025, 8, 26),
    }
    values.update(changes)
    return StateMarketEntry(**values)


def _quote(**changes: Any) -> ContractQuote:
    values: dict[str, Any] = {
        **KNOWN,
        "contract_id": "t:c:1",
        "venue_key": "quillmark",
        "yes_bid": Decimal("0.57"),
        "yes_ask": Decimal("0.59"),
        "last_trade": Decimal("0.58"),
    }
    values.update(changes)
    return ContractQuote(**values)


def _contract(**changes: Any) -> ExchangeContract:
    values: dict[str, Any] = {
        **KNOWN,
        "contract_id": "t:c:1",
        "venue_key": "quillmark",
        "title": "Home side wins",
        "status": "open",
        "event_id": "evt_nba_20260315_1",
        "market": "moneyline",
        "outcome_key": "home",
        "match": "exact",
    }
    values.update(changes)
    return ExchangeContract(**values)


def _fee(**changes: Any) -> FeeSchedule:
    values: dict[str, Any] = {
        **KNOWN,
        "venue_key": "quillmark",
        "formula": "rate_of_price_times_complement",
        "rate": Decimal("0.07"),
        "rounding": "up_to_cent_per_order",
        "effective_from": date(2025, 8, 26),
    }
    values.update(changes)
    return FeeSchedule(**values)


def _line(**stats: float) -> PlayerStatLine:
    return PlayerStatLine(player_id="plr_1", team_id="team_1", stats=stats)


def _box(**changes: Any) -> BoxScore:
    values: dict[str, Any] = {
        **KNOWN,
        "event_id": "evt_nba_20260314_3",
        "league": "nba",
        "status": "live",
        "score": Score(home=51, away=47),
        "players": [_line(points=7.0)],
    }
    values.update(changes)
    return BoxScore(**values)


def _status(**changes: Any) -> LineupStatus:
    values: dict[str, Any] = {
        **KNOWN,
        "event_id": "evt_nba_20260314_3",
        "team_id": "team_nba_hct",
        "player_id": "plr_nba_hct_1",
        "kind": "lineup",
        "status": "confirmed",
    }
    values.update(changes)
    return LineupStatus(**values)


def test_records_a_correct_real_provider_may_send_are_accepted() -> None:
    # A quarterback kneel-down: a negative stat is a real stat.
    assert _line(rushing_yards=-2.0, passing_yards=0.0).stats["rushing_yards"] == -2.0
    # A rule published now that takes effect next month, and one already ended.
    assert (
        _rule(effective_from=FROZEN_NOW.date() + timedelta(days=30)).effective_from
        > FROZEN_NOW.date()
    )
    assert _rule(effective_to=date(2025, 8, 27)).effective_to == date(2025, 8, 27)
    # A venue that quotes in fractions of a cent, near 0 and near 1.
    fine = _quote(yes_bid=Decimal("0.0015"), yes_ask=Decimal("0.9985"), last_trade=None)
    assert (fine.yes_bid, fine.yes_ask) == (Decimal("0.0015"), Decimal("0.9985"))
    assert _quote(yes_bid=None, yes_ask=None).last_trade == Decimal("0.58")
    # A spread or player-prop contract can be an exact match.
    spread = _contract(market="spread", line=-4.5)
    prop = _contract(market="points", outcome_key="over", line=24.5, player_id="plr_nba_hct_1")
    assert (spread.line, prop.player_id) == (-4.5, "plr_nba_hct_1")
    assert _contract(match="uncertain", market=None, outcome_key=None).match == "uncertain"
    unmatched = _contract(match="none", event_id=None, market=None, outcome_key=None)
    assert unmatched.event_id is None
    # The source's clock may run up to 60 s ahead of ours.
    assert _status(as_of=FROZEN_NOW + timedelta(seconds=60)).as_of > FROZEN_NOW
    # A source that itself says "unknown" is still a statement with a source and a time.
    assert _status(status="unknown").is_known is True
    assert _fee(formula="none", rate=None, rounding="none").rate is None
    assert _fee(formula="flat_per_contract", rate=None, flat_fee=Decimal("0.02")).flat_fee


BAD_RECORDS: dict[str, Any] = {
    "known record without a source": lambda: _market(source=None),
    "known record without an as-of time": lambda: _market(as_of=None),
    "unknown record with a source": lambda: StateMarketEntry(
        **KNOWN, state="TX", league="nba", market="threes", status="unknown"
    ),
    "unknown record with a source reference": lambda: StateMarketEntry(
        **PROV, state="TX", league="nba", market="threes", status="unknown", source_ref="x"
    ),
    "unknown record with a regulator": lambda: StateMarketEntry(
        **PROV, state="TX", league="nba", market="threes", status="unknown", regulator="Board"
    ),
    "naive fetched_at": lambda: _market(fetched_at=datetime(2026, 3, 14, 19, 30)),
    "naive as_of": lambda: _market(as_of=datetime(2026, 3, 14, 19, 30)),
    "as_of 61 s after fetched_at": lambda: _market(as_of=FROZEN_NOW + timedelta(seconds=61)),
    "no state with a known status": lambda: _market(state=None),
    "no league with a known status": lambda: _market(league=None),
    "a state that is not a state": lambda: _market(state="ZZ"),
    "a lower-case state": lambda: _market(state="co"),
    "approval that is not in force yet": lambda: _market(
        status="approved", effective_from=FROZEN_NOW.date() + timedelta(days=30)
    ),
    "licensed book without a state": lambda: StateBookEntry(
        **KNOWN, state=None, sportsbook_key="northline", status="licensed"
    ),
    "available venue without a state": lambda: VenueStateStatus(
        **KNOWN, venue_key="quillmark", state=None, status="available"
    ),
    "available venue without a venue": lambda: VenueStateStatus(
        **KNOWN, venue_key=None, state="NJ", status="available"
    ),
    "a status outside the vocabulary": lambda: _market(status="legal"),
    "an extra field": lambda: _market(note="x"),
    "a key that is not a key": lambda: _market(league="n b a"),
    "a 65-character id": lambda: _status(player_id="p" * 65),
    "a 41-character provider name": lambda: _market(provider="p" * 41),
    "a 201-character provider id": lambda: _market(provider_id="p" * 201),
    "an empty provider id": lambda: _market(provider_id=""),
    "a 121-character source": lambda: _market(source="s" * 121),
    "a status record without a source": lambda: _status(source=None, as_of=None),
    "a price of 0": lambda: _quote(yes_bid=Decimal("0")),
    "a price of 1": lambda: _quote(yes_ask=Decimal("1")),
    "a negative price": lambda: _quote(last_trade=Decimal("-0.01")),
    "a price with five decimal places": lambda: _quote(last_trade=Decimal("0.57001")),
    "bid above ask": lambda: _quote(yes_bid=Decimal("0.60"), yes_ask=Decimal("0.59")),
    "a quote without any price": lambda: _quote(yes_bid=None, yes_ask=None, last_trade=None),
    "an infinite stat": lambda: _line(points=float("inf")),
    "a stat that is not a number": lambda: _line(points=float("nan")),
    "41 stats": lambda: _line(**{f"s{n}": 1.0 for n in range(41)}),
    "a stat key that is not a key": lambda: PlayerStatLine(
        player_id="plr_1", team_id="team_1", stats={"passing yards": 1.0}
    ),
    "121 players": lambda: _box(
        players=[
            PlayerStatLine(player_id=f"plr_{n}", team_id="team_1", stats={"points": 1.0})
            for n in range(121)
        ]
    ),
    "the same player twice": lambda: _box(players=[_line(points=7.0), _line(points=8.0)]),
    "a box score before the start": lambda: _box(status="upcoming"),
    "a clock of 2 hours and a second": lambda: _box(period_seconds_left=7201),
    "effective_to not after effective_from": lambda: _rule(effective_to=date(2025, 8, 26)),
    "a 281-character rule detail": lambda: _rule(detail="d" * 281),
    "a rule for a state that is not a state": lambda: _rule(state="ZZ"),
    "an exact match without an event": lambda: _contract(event_id=None),
    "an exact match without an outcome": lambda: _contract(outcome_key=None),
    "an uncertain match without an event": lambda: _contract(match="uncertain", event_id=None),
    "no match but an event": lambda: _contract(match="none"),
    "no match but a line": lambda: _contract(
        match="none", event_id=None, market=None, outcome_key=None, line=1.5
    ),
    "a line that is not a number": lambda: _contract(line=float("nan")),
    "a rate formula without a rate": lambda: _fee(rate=None),
    "a rate above 1": lambda: _fee(rate=Decimal("1.01")),
    "a rate formula with a flat fee": lambda: _fee(flat_fee=Decimal("0.02")),
    "a flat formula without a flat fee": lambda: _fee(formula="flat_per_contract", rate=None),
    "no fee but a rate": lambda: _fee(formula="none"),
    "a venue without a source": lambda: ExchangeVenue(**PROV, key="quillmark", name="Quillmark"),
}


@pytest.mark.parametrize("what", sorted(BAD_RECORDS))
def test_bad_records_are_refused(what: str) -> None:
    with pytest.raises(ValidationError):
        BAD_RECORDS[what]()


def test_records_cannot_be_changed_after_they_are_built() -> None:
    record = _market()
    with pytest.raises(ValidationError):
        record.status = "approved"  # type: ignore[misc]


def test_a_lineup_record_gives_the_archive_its_fields() -> None:
    record = _status(as_of=FROZEN_NOW - timedelta(minutes=68), source_ref="ref-1")
    assert record.archive_values() == {
        "provider": "test",
        "provider_id": "t:1",
        "fetched_at": FROZEN_NOW,
        "event_id": "evt_nba_20260314_3",
        "team_id": "team_nba_hct",
        "player_id": "plr_nba_hct_1",
        "kind": "lineup",
        "status": "confirmed",
        "source": "Test source (synthetic)",
        "reported_at": FROZEN_NOW - timedelta(minutes=68),
    }


# ------------------------------------------------------------------- guard
class _Broken:
    """A provider that breaks the contract in whatever way the test asks."""

    name = "broken"
    data_mode = "none"

    def __init__(self, answer: Any, **by_method: Any) -> None:
        self.answer = answer
        self.by_method = by_method
        self.calls: list[tuple[Any, ...]] = []

    def now(self) -> datetime:
        return FROZEN_NOW

    def __getattr__(self, method: str) -> Any:
        def call(*arguments: Any) -> Any:
            self.calls.append((method, *arguments))
            answer = self.by_method.get(method, self.answer)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        return call


def _guard(kind_name: str, answer: Any, **by_method: Any) -> tuple[Any, _Broken]:
    kind = next(kind for kind in registry.FEED_KINDS if kind.name == kind_name)
    inner = _Broken(answer, **by_method)
    return kind.guard(inner), inner


def test_the_guard_answers_odd_keys_itself_and_never_passes_them_on() -> None:
    lineups, inner = _guard("lineups", [])
    for odd in ("", "x" * 300, "has space", None, 7):
        assert lineups.list_status(odd) == []
    assert inner.calls == []
    catalog, inner = _guard("state_catalog", [])
    answer = catalog.get_market_status("ZZ", "nba", "x" * 300)
    assert (answer.status, answer.state, answer.league, answer.market, answer.provider) == (
        "unknown",
        None,
        "nba",
        None,
        "broken",
    )
    assert catalog.list_markets("New Jersey") == []
    assert catalog.get_book_status("NJ", "").status == "unknown"
    assert inner.calls == []
    rules, inner = _guard("house_rules", [])
    assert rules.list_rules("northline", "nba", "points", "ZZ") == []
    assert inner.calls == []
    # A date that is not a calendar date is not "no date given": the answer is unknown and
    # the provider is not asked (a datetime used to raise TypeError inside the guard).
    for odd_date in (FROZEN_NOW, "2026-03-14", 20260314, 0.5):
        assert rules.list_rules("northline", "nba", "points", None, odd_date) == []
    assert inner.calls == []
    # No state given is passed on as no state; a state is passed on normalised; no date
    # given is passed on as the provider's UTC date, fixed once for the call.
    rules.list_rules("northline", "nba", "points")
    rules.list_rules("northline", "nba", "points", " nj ", date(2026, 3, 1))
    assert inner.calls == [
        ("list_rules", "northline", "nba", "points", None, date(2026, 3, 14)),
        ("list_rules", "northline", "nba", "points", "NJ", date(2026, 3, 1)),
    ]
    exchange, inner = _guard(
        "exchange", _fee(provider="broken"), get_contract=_contract(provider="broken")
    )
    for odd_date in (FROZEN_NOW, "2026-03-14", 20260314):
        assert exchange.get_fee_schedule("t:c:1", odd_date) is None
    for odd in ("", "x" * 300, None, 7):
        assert exchange.get_fee_schedule(odd) is None
        assert exchange.get_quote(odd) is None
    assert inner.calls == []
    assert exchange.get_fee_schedule("t:c:1") == _fee(provider="broken")
    assert inner.calls == [
        ("get_contract", "t:c:1"),
        ("get_fee_schedule", "t:c:1", date(2026, 3, 14)),
    ]


def test_the_guard_asks_for_a_quote_or_fee_only_of_a_contract_the_provider_knows() -> None:
    """A provider that would answer a quote or a fee for a contract it does not know is
    never asked: the answer is ``None`` (cannot price), as for any unknown contract."""
    exchange, inner = _guard(
        "exchange",
        None,
        get_quote=_quote(provider="broken"),
        get_fee_schedule=_fee(provider="broken"),
    )
    assert exchange.get_quote("t:c:1") is None
    assert exchange.get_fee_schedule("t:c:1") is None
    assert exchange.get_fee_schedule("t:c:1", date(2026, 3, 14)) is None
    assert {call[0] for call in inner.calls} == {"get_contract"}


GUARD_BREACHES: dict[str, Any] = {
    "201 status records": lambda: _guard(
        "lineups",
        [_status(player_id=f"plr_{n}", provider="broken") for n in range(201)],
    )[0].list_status("evt_nba_20260314_3"),
    "two status records for one subject and kind": lambda: _guard(
        "lineups", [_status(provider="broken"), _status(provider="broken", status="out")]
    )[0].list_status("evt_nba_20260314_3"),
    "a status record of another event": lambda: _guard("lineups", [_status(provider="broken")])[
        0
    ].list_status("evt_nba_20260314_0"),
    "a record under another provider's name": lambda: _guard("lineups", [_status()])[0].list_status(
        "evt_nba_20260314_3"
    ),
    "a record of the wrong type": lambda: _guard("lineups", [_market(provider="broken")])[
        0
    ].list_status("evt_nba_20260314_3"),
    "a list that is not a list": lambda: _guard("lineups", None)[0].list_status(
        "evt_nba_20260314_3"
    ),
    "a box score of another event": lambda: _guard("box_scores", _box(provider="broken"))[
        0
    ].get_box_score("evt_nba_20260314_0"),
    "51 rules": lambda: _guard(
        "house_rules", [_rule(provider="broken", rule_id=f"t:{n}") for n in range(51)]
    )[0].list_rules("northline", "nba", "points"),
    "two rules for one topic": lambda: _guard(
        "house_rules", [_rule(provider="broken"), _rule(provider="broken", rule_id="t:2")]
    )[0].list_rules("northline", "nba", "points"),
    "a rule of another sportsbook": lambda: _guard("house_rules", [_rule(provider="broken")])[
        0
    ].list_rules("cardinal", "nba", "points"),
    "a rule of another state": lambda: _guard(
        "house_rules", [_rule(provider="broken", state="CO")]
    )[0].list_rules("northline", "nba", "points", "NJ"),
    "a state rule when no state was given": lambda: _guard(
        "house_rules", [_rule(provider="broken", state="NJ")]
    )[0].list_rules("northline", "nba", "points"),
    "a rule not in force on the date": lambda: _guard("house_rules", [_rule(provider="broken")])[
        0
    ].list_rules("northline", "nba", "points", None, date(2025, 1, 1)),
    "a state that is not a state in the list": lambda: _guard("state_catalog", ["NJ", "ZZ"])[
        0
    ].list_states(),
    "a market row of another state": lambda: _guard("state_catalog", [_market(provider="broken")])[
        0
    ].list_markets("NJ"),
    "an unknown row in a market list": lambda: _guard(
        "state_catalog", [StateMarketEntry.unknown("broken", FROZEN_NOW, state="NJ")]
    )[0].list_markets("NJ"),
    "a market answer for another market": lambda: _guard(
        "state_catalog", _market(provider="broken")
    )[0].get_market_status("CO", "nba", "points"),
    "501 contracts": lambda: _guard(
        "exchange", [_contract(provider="broken", contract_id=f"t:{n}") for n in range(501)]
    )[0].list_contracts("evt_nba_20260315_1"),
    "a contract of another event": lambda: _guard("exchange", [_contract(provider="broken")])[
        0
    ].list_contracts("evt_nba_20260314_0"),
    "a contract of another venue": lambda: _guard("exchange", [_contract(provider="broken")])[
        0
    ].list_contracts("evt_nba_20260315_1", "fernhollow"),
    "a quote of another contract": lambda: _guard(
        "exchange",
        _quote(provider="broken"),
        get_contract=_contract(provider="broken", contract_id="t:c:2"),
    )[0].get_quote("t:c:2"),
    "a quote of another venue than the contract's": lambda: _guard(
        "exchange",
        _quote(provider="broken", venue_key="fernhollow"),
        get_contract=_contract(provider="broken"),
    )[0].get_quote("t:c:1"),
    "51 venue keys": lambda: _guard("venue_status", [f"v{n}" for n in range(51)])[
        0
    ].list_venue_keys(),
    "a matrix that does not cover every pair": lambda: _guard(
        "venue_status",
        [VenueStateStatus.unknown("broken", FROZEN_NOW, venue_key="v", state="NJ")],
        list_venue_keys=["v"],
    )[0].status_matrix(),
    "a matrix in another order": lambda: _guard(
        "venue_status",
        [
            VenueStateStatus.unknown("broken", FROZEN_NOW, venue_key="v", state=state)
            for state in reversed(US_STATE_CODES)
        ],
        list_venue_keys=["v"],
    )[0].status_matrix(),
    # Hard rule 6, as for the state catalog: a venue the registry does not list is unknown.
    "a known venue answer for a venue the registry does not list": lambda: _guard(
        "venue_status",
        VenueStateStatus(
            **{**KNOWN, "provider": "broken"}, venue_key="unlisted", state="TX", status="available"
        ),
        list_venue_keys=["quillmark"],
    )[0].get_status("unlisted", "TX"),
    "a venue answer for another state": lambda: _guard(
        "venue_status", VenueStateStatus.unknown("broken", FROZEN_NOW, venue_key="v", state="CO")
    )[0].get_status("v", "NJ"),
    # Records built without validation (``model_construct``, ``model_copy(update=...)``,
    # a nested record built that way): the guard validates every record again.
    "a box score of 121 players built without validation": lambda: _guard(
        "box_scores", _box(provider="broken").model_copy(update={"players": _players(121)})
    )[0].get_box_score("evt_nba_20260314_3"),
    "a stat line of 41 stats built without validation": lambda: _guard(
        "box_scores", _box(provider="broken", players=[_unchecked_line(41)])
    )[0].get_box_score("evt_nba_20260314_3"),
    "a box score of 500 players of 60 stats without a source": lambda: _guard(
        "box_scores",
        _box(provider="broken").model_copy(
            update={
                "players": [_unchecked_line(60, f"plr_{n}") for n in range(500)],
                "source": None,
                "as_of": None,
            }
        ),
    )[0].get_box_score("evt_nba_20260314_3"),
    "a known market answer without a source built without validation": lambda: _guard(
        "state_catalog",
        _market(provider="broken", state="TX", status="approved").model_copy(
            update={"source": None, "as_of": None}
        ),
        list_states=["TX"],
    )[0].get_market_status("TX", "nba", "threes"),
    "a provider that cannot build its record": lambda: _guard("box_scores", _validation_error())[
        0
    ].get_box_score("evt_nba_20260314_3"),
    # Hard rule 6: a known answer only for a state the catalog lists.
    "an approval in a state the catalog does not list": lambda: _guard(
        "state_catalog",
        _market(provider="broken", state="TX", status="approved"),
        list_states=["CO"],
    )[0].get_market_status("TX", "nba", "threes"),
    "market rows of a state the catalog does not list": lambda: _guard(
        "state_catalog", [_market(provider="broken", state="TX")], list_states=["CO"]
    )[0].list_markets("TX"),
    "a licence in a state the catalog does not list": lambda: _guard(
        "state_catalog", _book(state="TX"), list_states=["CO"]
    )[0].get_book_status("TX", "northline"),
    "a book answer for another sportsbook": lambda: _guard(
        "state_catalog", _book(sportsbook_key="cardinal"), list_states=["CO"]
    )[0].get_book_status("CO", "northline"),
    "a book answer for another state": lambda: _guard(
        "state_catalog", _book(state="NJ"), list_states=["CO", "NJ"]
    )[0].get_book_status("CO", "northline"),
    "a contract matched to no event": lambda: _guard(
        "exchange",
        [_contract(provider="broken", match="none", event_id=None, market=None, outcome_key=None)],
    )[0].list_contracts("evt_nba_20260315_1"),
    "another contract than the one asked for": lambda: _guard(
        "exchange", _contract(provider="broken")
    )[0].get_contract("t:c:2"),
    "a fee schedule not in force on the date": lambda: _guard(
        "exchange", _fee(provider="broken"), get_contract=_contract(provider="broken")
    )[0].get_fee_schedule("t:c:1", date(2025, 1, 1)),
    "a fee schedule of another venue than the contract's": lambda: _guard(
        "exchange",
        _fee(provider="broken", venue_key="fernhollow"),
        get_contract=_contract(provider="broken"),
    )[0].get_fee_schedule("t:c:1"),
}


def _players(count: int) -> list[PlayerStatLine]:
    return [
        PlayerStatLine(player_id=f"plr_{n}", team_id="team_1", stats={"points": 1.0})
        for n in range(count)
    ]


def _unchecked_line(stats: int, player_id: str = "plr_1") -> PlayerStatLine:
    return PlayerStatLine.model_construct(
        player_id=player_id, team_id="team_1", stats={f"s{n}": 1.0 for n in range(stats)}
    )


def _book(**changes: Any) -> StateBookEntry:
    values: dict[str, Any] = {
        **KNOWN,
        "provider": "broken",
        "state": "CO",
        "sportsbook_key": "northline",
        "status": "licensed",
    }
    values.update(changes)
    return StateBookEntry(**values)


def _validation_error() -> ValidationError:
    try:
        _box(provider="broken", players=_players(121))
    except ValidationError as error:
        return error
    raise AssertionError("121 players must not validate")


def test_a_correct_answer_passes_the_guard_unchanged() -> None:
    """The guard's checks refuse only what breaks the contract: each correct answer of the
    breaches above, given as such, reaches the consumer equal to what the provider sent."""
    box = _box(provider="broken", players=_players(120))
    assert _guard("box_scores", box)[0].get_box_score("evt_nba_20260314_3") == box
    market = _market(provider="broken", state="TX", status="approved")
    catalog = _guard("state_catalog", market, list_states=["TX"])[0]
    assert catalog.get_market_status("TX", "nba", "threes") == market
    book = _book()
    assert (
        _guard("state_catalog", book, list_states=["CO"])[0].get_book_status("CO", "northline")
        == book
    )
    fee, contract = _fee(provider="broken"), _contract(provider="broken")
    exchange = _guard("exchange", fee, get_contract=contract)[0]
    assert exchange.get_fee_schedule("t:c:1", date(2026, 3, 14)) == fee
    assert _guard("exchange", contract)[0].get_contract("t:c:1") == contract
    quote = _quote(provider="broken")
    assert _guard("exchange", quote, get_contract=contract)[0].get_quote("t:c:1") == quote
    listed = VenueStateStatus(
        **{**KNOWN, "provider": "broken"}, venue_key="quillmark", state="TX", status="available"
    )
    venues = _guard("venue_status", listed, list_venue_keys=["quillmark"])[0]
    assert venues.get_status("quillmark", "TX") == listed
    # An unknown answer for a venue that is not listed is the right answer.
    unlisted = VenueStateStatus.unknown("broken", FROZEN_NOW, venue_key="unlisted", state="TX")
    venues = _guard("venue_status", unlisted, list_venue_keys=["quillmark"])[0]
    assert venues.get_status("unlisted", "TX") == unlisted


@pytest.mark.parametrize("what", sorted(GUARD_BREACHES))
def test_the_guard_refuses_a_provider_that_breaks_the_contract(what: str) -> None:
    """Refused, not truncated or passed on: a wrong answer never reaches a consumer."""
    with pytest.raises(FeedContractError):
        GUARD_BREACHES[what]()


def test_the_caps_are_the_documented_numbers() -> None:
    assert (
        common.MAX_STATUS_RECORDS,
        common.MAX_BOX_SCORE_PLAYERS,
        common.MAX_PLAYER_STATS,
        common.MAX_RULES,
        common.MAX_STATE_MARKETS,
        common.MAX_CONTRACTS,
        common.MAX_VENUES,
        common.MAX_KEY_LENGTH,
        common.MAX_PROVIDER_ID_LENGTH,
    ) == (200, 120, 40, 50, 2000, 500, 50, 64, 200)
    assert common.MAX_VENUES * len(US_STATE_CODES) == 2550


def test_unknown_providers_use_the_clock_they_are_given() -> None:
    moment = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    for kind in registry.FEED_KINDS:
        assert kind.unknown(lambda: moment).now() == moment
        assert kind.unknown().now().tzinfo is not None


# ----------------------------------------------------------- a clock that ticks
class _TickingClock:
    """A clock that moves on by ``step`` every time it is read, as a real one does."""

    def __init__(self, start: datetime, step: timedelta = timedelta(milliseconds=1)) -> None:
        self.time, self.step = start, step

    def __call__(self) -> datetime:
        self.time += self.step
        return self.time


def _kind(name: str) -> registry.FeedKind:
    return next(kind for kind in registry.FEED_KINDS if kind.name == name)


def test_a_contract_leaving_the_window_at_midnight_gives_none_never_a_refusal() -> None:
    """The fixture's window moves at UTC midnight. A fee or quote asked of a contract on
    the oldest day of the window, while the clock passes midnight, is the answer or
    ``None``; the guard never refuses it (it used to look the contract up again after the
    provider had answered, and refuse when the contract had gone)."""
    midnight = datetime(2026, 3, 15, tzinfo=UTC)
    oldest = (midnight.date() - timedelta(days=1 + WINDOW_DAYS_BACK)).strftime("%Y%m%d")
    contract_id = f"fix:quillmark:evt_nba_{oldest}_0:moneyline:home"
    answers: dict[str, int] = {"fee": 0, "none": 0}
    for offset_ms in range(-200, 1):
        clock = _TickingClock(midnight + timedelta(milliseconds=offset_ms))
        exchange = _kind("exchange").guard(
            _kind("exchange").fixture(SyntheticProvider(seed=20260101, clock=clock))
        )
        fee = exchange.get_fee_schedule(contract_id)
        exchange.get_quote(contract_id)
        answers["fee" if fee is not None else "none"] += 1
    # Both sides of midnight were reached: before it the contract is known, after it not.
    assert answers["fee"] and answers["none"], answers


class _RuleEndingAtMidnight:
    """A correct provider whose only rule ends at UTC midnight of 2026-03-15 (in force up
    to, not including, that date). It dates a lookup by its own clock when no date is
    given, as the interface says."""

    name = "ticking"
    data_mode = "none"

    def __init__(self, clock: _TickingClock) -> None:
        self.now = clock

    def list_rules(
        self, sportsbook_key: str, league: str, market: str, state: Any, on_date: Any
    ) -> list[HouseRule]:
        day = on_date or self.now().astimezone(UTC).date()
        rule = _rule(
            provider=self.name,
            fetched_at=self.now(),
            as_of=datetime(2026, 3, 1, tzinfo=UTC),
            effective_to=date(2026, 3, 15),
        )
        return [rule] if rule.in_force_on(day) else []


def test_a_rule_ending_at_midnight_is_judged_on_the_day_the_provider_was_asked_about() -> None:
    """The guard fixes the day once, before it asks, and passes it on, so the provider and
    the guard judge the rule on the same day (it used to recompute the day after the
    provider had answered, and refuse a rule that had just ended)."""
    midnight = datetime(2026, 3, 15, tzinfo=UTC)
    for offset_ms in range(-5, 3):
        clock = _TickingClock(midnight + timedelta(milliseconds=offset_ms))
        rules = _kind("house_rules").guard(_RuleEndingAtMidnight(clock))
        answer = rules.list_rules("northline", "nba", "points")
        assert len(answer) in (0, 1)
