"""The contract suite of the P0.5 data feeds.

Every implementation of a feed interface must pass every check of its kind: the synthetic
fixture provider, the provider that knows nothing, and any licensed provider added later.
To put a new provider under contract, add a :class:`Subject` for it to :func:`subjects`
(wrapped by the kind's guard, as the registry hands it out) with sample keys for which
it has data. ``tests/test_feed_contracts.py`` runs every check against every subject.

A check must not pass on nothing: for a subject that says it has data, the sampled
lookups have to return at least one known record.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from typing import Any

from pydantic import BaseModel

from oddvex_api.providers import ProviderHealth, SyntheticProvider
from oddvex_api.providers.base import MAX_CLOCK_SKEW_SECONDS
from oddvex_api.providers.feeds import (
    BoxScore,
    ContractQuote,
    ExchangeContract,
    ExchangeVenue,
    FeeSchedule,
    HouseRule,
    LineupStatus,
    SlipReading,
    StateBookEntry,
    StateMarketEntry,
    VenueStateStatus,
    common,
    registry,
)
from oddvex_api.providers.feeds.common import US_STATE_CODES, FeedRecord
from oddvex_api.providers.feeds.slip_reader import (
    MAX_SLIP_IMAGE_BYTES,
    MAX_SLIP_LINE_CHARS,
    MAX_SLIP_LINES,
    SLIP_MEDIA_TYPES,
)

from .conftest import FROZEN_NOW

#: Well-formed keys that no provider lists.
NO_EVENT = "evt_none"
NO_BOOK = "no-such-book"
NO_VENUE = "no-such-venue"
NO_LEAGUE = "no-such-league"
NO_MARKET = "no-such-market"
NO_CONTRACT = "no-such-contract"
#: Keys that are not keys at all. A lookup answers "unknown" for them and never raises.
ODD_KEYS: tuple[Any, ...] = ("", " ", "x" * 300, "has space", "a/b", "tab\there", "naïve", None, 7)
#: Values that are not one of the 51 state codes.
BAD_STATES: tuple[Any, ...] = (None, "", " ", "ZZ", "PR", "New Jersey", "N J", "x" * 300, 7)
#: Words that would mean the exchange interface does more than read.
WAGER_WORDS = ("order", "buy", "sell", "trade", "account", "balance", "deposit", "withdraw", "bet")


@dataclass(frozen=True)
class Samples:
    """Keys the checks probe. For a subject with data each must give a known answer."""

    #: Lineups: an event with status records.
    status_event: str = "evt_nba_20260314_3"
    #: Box scores: an event in progress or finished, and one that has not started.
    box_event: str = "evt_nba_20260314_3"
    not_started_event: str = "evt_nhl_20260314_3"
    #: House rules: a sportsbook, league and market with rules, and a state to ask for.
    rule_book: str = "northline"
    rule_league: str = "nba"
    rule_market: str = "points"
    rule_state: str = "NJ"
    #: State catalog: a listed state, one of its markets and one of its sportsbooks.
    listed_state: str = "NJ"
    market_league: str = "nba"
    market_key: str = "points"
    book_key: str = "northline"
    #: Exchange: an event with at least one contract that has a quote and a fee schedule.
    contract_event: str = "evt_nba_20260315_1"
    #: Venue status: a venue and a state with a known status.
    venue_key: str = "quillmark"
    venue_state: str = "NJ"
    #: Slip reader: an image the reader can read (fixture image 1, a PNG).
    slip_image: int = 1


@dataclass(frozen=True)
class Subject:
    kind: str
    label: str
    #: The provider as the registry hands it out: inside the kind's guard.
    provider: Any
    has_data: bool
    samples: Samples = Samples()


Check = Callable[[Subject], None]


def subjects() -> list[Subject]:
    sports = SyntheticProvider(seed=20260101, clock=lambda: FROZEN_NOW)
    found: list[Subject] = []
    for kind in registry.FEED_KINDS:
        found.append(Subject(kind.name, "fixture", kind.guard(kind.fixture(sports)), True))
        found.append(
            Subject(kind.name, "unknown", kind.guard(kind.unknown(lambda: FROZEN_NOW)), False)
        )
    return found


# ----------------------------------------------------------------- helpers
def assert_record(subject: Subject, record: Any, model: type[FeedRecord]) -> None:
    """What holds for every record of every feed."""
    assert type(record) is model, (type(record), model)
    # An adapter that built the record without validation is caught here.
    assert model.model_validate(record.model_dump()) == record
    assert record.provider == subject.provider.name
    assert 1 <= len(record.provider_id) <= common.MAX_PROVIDER_ID_LENGTH
    assert record.fetched_at.tzinfo is not None
    if record.is_known:
        assert record.source, record
        assert record.as_of is not None and record.as_of.tzinfo is not None, record
        assert record.as_of <= record.fetched_at + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS)
    else:
        assert record.source is None and record.source_ref is None and record.as_of is None


def assert_unknown(subject: Subject, record: Any, model: type[FeedRecord]) -> None:
    assert_record(subject, record, model)
    assert record.status == "unknown", record
    assert record.is_known is False
    assert record.permitted is False  # type: ignore[attr-defined]


def utc_today(subject: Subject) -> date:
    """The date the feeds date their answers by: the UTC date of the provider's clock,
    whatever the clock's own timezone (as the guard and the fixtures do)."""
    return subject.provider.now().astimezone(UTC).date()  # type: ignore[no-any-return]


def facts(record: BaseModel) -> dict[str, Any]:
    """A record without the time it was fetched at."""
    return record.model_dump(exclude={"fetched_at"})


def check_identity(subject: Subject) -> None:
    provider = subject.provider
    assert isinstance(provider.name, str) and 1 <= len(provider.name) <= 40
    assert isinstance(provider.data_mode, str) and provider.data_mode
    assert provider.now().tzinfo is not None
    health = provider.health()
    assert isinstance(health, ProviderHealth)
    assert health.provider == provider.name and health.data_mode == provider.data_mode
    assert health.status in ("ok", "degraded", "down")


# ----------------------------------------------------------------- lineups
def check_lineup_records(subject: Subject) -> None:
    records = subject.provider.list_status(subject.samples.status_event)
    assert isinstance(records, list)
    assert len(records) <= common.MAX_STATUS_RECORDS
    if subject.has_data:
        assert records, "a subject with data returns status records for its sample event"
    for record in records:
        assert_record(subject, record, LineupStatus)
        assert record.event_id == subject.samples.status_event
        # A status record is always a statement by a source at a time.
        assert record.is_known and record.source and record.as_of is not None


def check_lineup_one_record_per_subject_and_kind(subject: Subject) -> None:
    records = subject.provider.list_status(subject.samples.status_event)
    keys = [(r.event_id, r.team_id, r.player_id, r.kind) for r in records]
    assert len(keys) == len(set(keys))


def check_lineup_repeat_call_changes_nothing_the_archive_compares(subject: Subject) -> None:
    def compared() -> dict[Any, Any]:
        return {
            (r.event_id, r.team_id, r.player_id, r.kind): (
                r.status,
                r.source,
                r.as_of,
                r.provider_id,
            )
            for r in subject.provider.list_status(subject.samples.status_event)
        }

    assert compared() == compared()


def check_lineup_unlisted_and_odd_events_give_nothing(subject: Subject) -> None:
    for key in (NO_EVENT, *ODD_KEYS):
        assert subject.provider.list_status(key) == [], key


# -------------------------------------------------------------- box scores
def check_box_score_record(subject: Subject) -> None:
    box = subject.provider.get_box_score(subject.samples.box_event)
    if subject.has_data:
        assert box is not None, "a subject with data returns a box score for its sample event"
    if box is None:
        return
    assert_record(subject, box, BoxScore)
    assert box.event_id == subject.samples.box_event
    assert box.status in ("live", "final")
    assert len(box.players) <= common.MAX_BOX_SCORE_PLAYERS
    if subject.has_data:
        assert box.players, "a subject with data returns at least one stat line"


def check_box_score_stat_lines(subject: Subject) -> None:
    box = subject.provider.get_box_score(subject.samples.box_event)
    if box is None:
        assert not subject.has_data
        return
    assert len({line.player_id for line in box.players}) == len(box.players)
    for line in box.players:
        assert common.clean_key(line.player_id) and common.clean_key(line.team_id)
        assert len(line.stats) <= common.MAX_PLAYER_STATS
        for key, value in line.stats.items():
            assert common.clean_key(key) == key
            assert math.isfinite(value)
    if box.status == "final":
        assert box.period_seconds_left is None


def check_box_score_none_before_the_start_and_for_unlisted_events(subject: Subject) -> None:
    assert subject.provider.get_box_score(subject.samples.not_started_event) is None
    for key in (NO_EVENT, *ODD_KEYS):
        assert subject.provider.get_box_score(key) is None, key


# ------------------------------------------------------------- house rules
def _rules(subject: Subject, **overrides: Any) -> list[HouseRule]:
    s = subject.samples
    arguments: dict[str, Any] = {
        "sportsbook_key": s.rule_book,
        "league": s.rule_league,
        "market": s.rule_market,
    }
    arguments.update(overrides)
    rows = subject.provider.list_rules(**arguments)
    assert isinstance(rows, list)
    return rows  # type: ignore[no-any-return]


def check_rule_rows(subject: Subject) -> None:
    s = subject.samples
    rows = _rules(subject)
    assert len(rows) <= common.MAX_RULES
    if subject.has_data:
        assert rows, "a subject with data returns rules for its sample lookup"
    for row in rows:
        assert_record(subject, row, HouseRule)
        # F27: every rule row has a source and a date.
        assert row.source and row.as_of is not None and row.effective_from is not None
        assert (row.sportsbook_key, row.league, row.market) == (
            s.rule_book,
            s.rule_league,
            s.rule_market,
        )
        assert row.verification in ("verified", "unverified")


def check_rule_one_row_per_topic_in_force_on_the_date(subject: Subject) -> None:
    today = utc_today(subject)
    for on_date in (None, today, today - timedelta(days=300), today + timedelta(days=300)):
        rows = _rules(subject, on_date=on_date)
        asked = on_date or today
        assert len({row.topic for row in rows}) == len(rows)
        for row in rows:
            assert row.effective_from <= asked
            assert row.effective_to is None or asked < row.effective_to


def check_rule_state_handling(subject: Subject) -> None:
    s = subject.samples
    # No state given: only the rows the source states without a state.
    assert all(row.state is None for row in _rules(subject, state=None))
    # A state given: its own row where there is one, else the row without a state.
    for_state = _rules(subject, state=s.rule_state)
    assert all(row.state in (None, s.rule_state) for row in for_state)
    assert {row.topic for row in for_state} >= {row.topic for row in _rules(subject)}
    assert facts_list(for_state) == facts_list(_rules(subject, state=s.rule_state.lower()))
    # A value that is not a state is not "no state": nothing is returned.
    for bad in BAD_STATES:
        if bad is not None:
            assert _rules(subject, state=bad) == [], bad


def check_rule_unlisted_and_odd_keys_give_nothing(subject: Subject) -> None:
    for key in (NO_BOOK, *ODD_KEYS):
        assert _rules(subject, sportsbook_key=key) == [], key
    for key in (NO_LEAGUE, *ODD_KEYS):
        assert _rules(subject, league=key) == [], key
    for key in (NO_MARKET, *ODD_KEYS):
        assert _rules(subject, market=key) == [], key


def facts_list(records: list[Any]) -> list[dict[str, Any]]:
    return [facts(record) for record in records]


# ----------------------------------------------------------- state catalog
def check_catalog_states(subject: Subject) -> None:
    states = subject.provider.list_states()
    assert len(states) == len(set(states))
    assert set(states) <= set(US_STATE_CODES)
    if subject.has_data:
        assert subject.samples.listed_state in states


def check_catalog_markets_are_listed_exactly_for_the_listed_states(subject: Subject) -> None:
    listed = set(subject.provider.list_states())
    for state in US_STATE_CODES:
        rows = subject.provider.list_markets(state)
        assert bool(rows) == (state in listed), state
        assert len(rows) <= common.MAX_STATE_MARKETS
        assert len({(row.league, row.market) for row in rows}) == len(rows)
        for row in rows:
            assert_record(subject, row, StateMarketEntry)
            assert row.is_known and row.state == state
            assert row.permitted == (row.status == "approved")


def check_catalog_market_status_agrees_with_the_list(subject: Subject) -> None:
    s = subject.samples
    for state in subject.provider.list_states():
        rows = subject.provider.list_markets(state)
        for row in rows:
            found = subject.provider.get_market_status(state, row.league, row.market)
            assert facts(found) == facts(row)
        # Listed state, market not in its list: unknown, never "approved by omission".
        missing = subject.provider.get_market_status(state, NO_LEAGUE, NO_MARKET)
        assert_unknown(subject, missing, StateMarketEntry)
        assert (missing.state, missing.league, missing.market) == (state, NO_LEAGUE, NO_MARKET)
    if subject.has_data:
        known = subject.provider.get_market_status(s.listed_state, s.market_league, s.market_key)
        assert_record(subject, known, StateMarketEntry)
        assert known.is_known, "a subject with data knows its sample market"


def check_catalog_unlisted_states_are_unknown(subject: Subject) -> None:
    s = subject.samples
    listed = set(subject.provider.list_states())
    for state in US_STATE_CODES:
        if state in listed:
            continue
        assert subject.provider.list_markets(state) == []
        market = subject.provider.get_market_status(state, s.market_league, s.market_key)
        assert_unknown(subject, market, StateMarketEntry)
        assert market.state == state
        book = subject.provider.get_book_status(state, s.book_key)
        assert_unknown(subject, book, StateBookEntry)
        assert book.state == state


def check_catalog_invalid_states_and_odd_keys_are_unknown(subject: Subject) -> None:
    s = subject.samples
    for bad in BAD_STATES:
        assert subject.provider.list_markets(bad) == [], bad
        market = subject.provider.get_market_status(bad, s.market_league, s.market_key)
        assert_unknown(subject, market, StateMarketEntry)
        assert market.state is None
        book = subject.provider.get_book_status(bad, s.book_key)
        assert_unknown(subject, book, StateBookEntry)
        assert book.state is None
    for odd in ODD_KEYS:
        market = subject.provider.get_market_status(s.listed_state, odd, s.market_key)
        assert_unknown(subject, market, StateMarketEntry)
        assert market.league is None
        market = subject.provider.get_market_status(s.listed_state, s.market_league, odd)
        assert_unknown(subject, market, StateMarketEntry)
        assert market.market is None
        book = subject.provider.get_book_status(s.listed_state, odd)
        assert_unknown(subject, book, StateBookEntry)
        assert book.sportsbook_key is None


def check_catalog_lower_case_state_is_accepted(subject: Subject) -> None:
    s = subject.samples
    lower = f" {s.listed_state.lower()} "
    assert facts_list(subject.provider.list_markets(lower)) == facts_list(
        subject.provider.list_markets(s.listed_state)
    )
    assert facts(subject.provider.get_market_status(lower, s.market_league, s.market_key)) == facts(
        subject.provider.get_market_status(s.listed_state, s.market_league, s.market_key)
    )


def check_catalog_book_status(subject: Subject) -> None:
    s = subject.samples
    book = subject.provider.get_book_status(s.listed_state, s.book_key)
    assert_record(subject, book, StateBookEntry)
    assert book.permitted == (book.status == "licensed")
    if subject.has_data:
        assert book.is_known, "a subject with data knows its sample sportsbook"
        assert (book.state, book.sportsbook_key) == (s.listed_state, s.book_key)
    missing = subject.provider.get_book_status(s.listed_state, NO_BOOK)
    assert_unknown(subject, missing, StateBookEntry)
    # A valid state code is echoed whether or not the provider lists it.
    assert (missing.state, missing.sportsbook_key) == (s.listed_state, NO_BOOK)


# ---------------------------------------------------------------- exchange
def _contracts(subject: Subject) -> list[ExchangeContract]:
    rows = subject.provider.list_contracts(subject.samples.contract_event)
    assert isinstance(rows, list)
    return rows  # type: ignore[no-any-return]


def check_exchange_venues(subject: Subject) -> None:
    venues = subject.provider.list_venues()
    assert len(venues) <= common.MAX_VENUES
    assert len({venue.key for venue in venues}) == len(venues)
    if subject.has_data:
        assert venues, "a subject with data lists at least one venue"
    for venue in venues:
        assert_record(subject, venue, ExchangeVenue)


def check_exchange_contracts(subject: Subject) -> None:
    event_id = subject.samples.contract_event
    venues = {venue.key for venue in subject.provider.list_venues()}
    rows = _contracts(subject)
    assert len(rows) <= common.MAX_CONTRACTS
    if subject.has_data:
        assert rows, "a subject with data lists contracts for its sample event"
    assert len({row.contract_id for row in rows}) == len(rows)
    for row in rows:
        assert_record(subject, row, ExchangeContract)
        assert row.event_id == event_id
        # A contract listed for an event is matched to it, surely or not.
        assert row.match in ("exact", "uncertain")
        assert row.venue_key in venues
    for venue in venues:
        only = subject.provider.list_contracts(event_id, venue)
        assert facts_list(only) == facts_list([row for row in rows if row.venue_key == venue])
    assert subject.provider.list_contracts(event_id, None) == rows


def check_exchange_get_contract_agrees_with_the_list(subject: Subject) -> None:
    for row in _contracts(subject):
        assert subject.provider.get_contract(row.contract_id) == row


def check_exchange_quotes(subject: Subject) -> None:
    quoted = 0
    for row in _contracts(subject):
        quote = subject.provider.get_quote(row.contract_id)
        if quote is None:
            continue
        quoted += 1
        assert_record(subject, quote, ContractQuote)
        assert (quote.contract_id, quote.venue_key) == (row.contract_id, row.venue_key)
        prices = [quote.yes_bid, quote.yes_ask, quote.last_trade]
        assert any(price is not None for price in prices)
        assert all(0 < price < 1 for price in prices if price is not None)
        if quote.yes_bid is not None and quote.yes_ask is not None:
            assert quote.yes_bid <= quote.yes_ask
    if subject.has_data:
        assert quoted, "a subject with data quotes at least one contract of its sample event"


def check_exchange_fee_schedules(subject: Subject) -> None:
    today = utc_today(subject)
    found = 0
    for row in _contracts(subject):
        for on_date in (None, today):
            fee = subject.provider.get_fee_schedule(row.contract_id, on_date)
            if fee is None:
                continue
            found += 1
            assert_record(subject, fee, FeeSchedule)
            assert fee.venue_key == row.venue_key
            assert fee.effective_from <= today
    if subject.has_data:
        assert found, "a subject with data has a fee schedule for a contract of its sample event"


def check_exchange_unlisted_and_odd_keys_give_nothing(subject: Subject) -> None:
    event_id = subject.samples.contract_event
    for key in (NO_EVENT, *ODD_KEYS):
        assert subject.provider.list_contracts(key) == [], key
    for key in (NO_VENUE, *(odd for odd in ODD_KEYS if odd is not None)):
        assert subject.provider.list_contracts(event_id, key) == [], key
    for key in (NO_CONTRACT, *ODD_KEYS):
        assert subject.provider.get_contract(key) is None, key
        assert subject.provider.get_quote(key) is None, key
        assert subject.provider.get_fee_schedule(key) is None, key
        assert subject.provider.get_fee_schedule(key, date(2026, 3, 14)) is None, key


def check_exchange_is_read_only(subject: Subject) -> None:
    """Hard rule 1: nothing on an exchange provider places an order or touches an account."""
    public = [name for name in dir(subject.provider) if not name.startswith("_")]
    for name in public:
        assert not any(word in name for word in WAGER_WORDS), name


# ------------------------------------------------------------ venue status
def check_venue_keys(subject: Subject) -> None:
    keys = subject.provider.list_venue_keys()
    assert len(keys) <= common.MAX_VENUES
    assert len(set(keys)) == len(keys)
    assert all(common.clean_key(key) == key for key in keys)
    if subject.has_data:
        assert subject.samples.venue_key in keys


def check_venue_matrix_covers_every_pair_in_order(subject: Subject) -> None:
    """F40: the registry covers every venue-state pair."""
    keys = subject.provider.list_venue_keys()
    matrix = subject.provider.status_matrix()
    assert [(row.venue_key, row.state) for row in matrix] == [
        (key, state) for key in keys for state in US_STATE_CODES
    ]
    for row in matrix:
        assert_record(subject, row, VenueStateStatus)
        assert row.permitted == (row.status == "available")


def check_venue_status_agrees_with_the_matrix(subject: Subject) -> None:
    s = subject.samples
    for row in subject.provider.status_matrix():
        assert facts(subject.provider.get_status(row.venue_key, row.state)) == facts(row)
    if subject.has_data:
        known = subject.provider.get_status(s.venue_key, s.venue_state)
        assert known.is_known, "a subject with data knows its sample venue and state"
        lower = subject.provider.get_status(s.venue_key, f" {s.venue_state.lower()} ")
        assert facts(lower) == facts(known)


def check_venue_unlisted_invalid_and_odd_are_unknown(subject: Subject) -> None:
    s = subject.samples
    for state in US_STATE_CODES:
        missing = subject.provider.get_status(NO_VENUE, state)
        assert_unknown(subject, missing, VenueStateStatus)
        assert (missing.venue_key, missing.state) == (NO_VENUE, state)
    for bad in BAD_STATES:
        answer = subject.provider.get_status(s.venue_key, bad)
        assert_unknown(subject, answer, VenueStateStatus)
        assert answer.state is None
    for odd in ODD_KEYS:
        answer = subject.provider.get_status(odd, s.venue_state)
        assert_unknown(subject, answer, VenueStateStatus)
        assert answer.venue_key is None


# ------------------------------------------------------------- slip reader
def _slip_image(subject: Subject) -> bytes:
    # The fixture images are synthetic 16 x 16 PNGs; the registry's fixture module is
    # closed to code outside the package, not to the contract suite.
    from oddvex_api.providers.feeds.fixture import slip_image

    return slip_image(subject.samples.slip_image)


def check_slip_reading_record(subject: Subject) -> None:
    reading = subject.provider.read_slip(_slip_image(subject), "image/png")
    if not subject.has_data:
        assert reading is None
        return
    assert reading is not None, "a subject with data reads its sample image"
    assert_record(subject, reading, SlipReading)
    assert reading.is_known and reading.media_type == "image/png"
    assert 1 <= len(reading.lines) <= MAX_SLIP_LINES
    assert all(len(line) <= MAX_SLIP_LINE_CHARS for line in reading.lines)
    assert all(line.isprintable() for line in reading.lines)


def check_slip_reading_is_text_only(subject: Subject) -> None:
    """A reading holds lines of text and nothing that would be a number OddVex shows: no
    price, line, market or match field. The parser decides what the text says."""
    own = set(SlipReading.model_fields) - set(FeedRecord.model_fields)
    assert own == {"media_type", "lines"}, own
    reading = subject.provider.read_slip(_slip_image(subject), "image/png")
    if reading is not None:
        assert all(isinstance(line, str) for line in reading.lines)


def check_slip_repeat_read_changes_nothing(subject: Subject) -> None:
    image = _slip_image(subject)
    first = subject.provider.read_slip(image, "image/png")
    second = subject.provider.read_slip(image, "image/png")
    assert (first is None) == (second is None)
    if first is not None and second is not None:
        assert facts(first) == facts(second)


def check_slip_unreadable_images_give_nothing(subject: Subject) -> None:
    image = _slip_image(subject)
    odd: tuple[tuple[Any, Any], ...] = (
        (b"", "image/png"),
        (b"not an image", "image/png"),
        (image + b"\x00", "image/png"),
        (b"\x89PNG" + b"\x00" * (MAX_SLIP_IMAGE_BYTES + 1), "image/png"),
        (image, "image/gif"),
        (image, "text/plain"),
        (image, None),
        (image, 7),
        ("text", "image/png"),
        (None, "image/png"),
    )
    for data, media_type in odd:
        assert subject.provider.read_slip(data, media_type) is None, (data[:8], media_type)
    for media_type in SLIP_MEDIA_TYPES:
        if media_type != "image/png":
            assert subject.provider.read_slip(image, media_type) is None, media_type


CHECKS: dict[str, tuple[Check, ...]] = {
    "lineups": (
        check_identity,
        check_lineup_records,
        check_lineup_one_record_per_subject_and_kind,
        check_lineup_repeat_call_changes_nothing_the_archive_compares,
        check_lineup_unlisted_and_odd_events_give_nothing,
    ),
    "box_scores": (
        check_identity,
        check_box_score_record,
        check_box_score_stat_lines,
        check_box_score_none_before_the_start_and_for_unlisted_events,
    ),
    "house_rules": (
        check_identity,
        check_rule_rows,
        check_rule_one_row_per_topic_in_force_on_the_date,
        check_rule_state_handling,
        check_rule_unlisted_and_odd_keys_give_nothing,
    ),
    "state_catalog": (
        check_identity,
        check_catalog_states,
        check_catalog_markets_are_listed_exactly_for_the_listed_states,
        check_catalog_market_status_agrees_with_the_list,
        check_catalog_unlisted_states_are_unknown,
        check_catalog_invalid_states_and_odd_keys_are_unknown,
        check_catalog_lower_case_state_is_accepted,
        check_catalog_book_status,
    ),
    "exchange": (
        check_identity,
        check_exchange_venues,
        check_exchange_contracts,
        check_exchange_get_contract_agrees_with_the_list,
        check_exchange_quotes,
        check_exchange_fee_schedules,
        check_exchange_unlisted_and_odd_keys_give_nothing,
        check_exchange_is_read_only,
    ),
    "venue_status": (
        check_identity,
        check_venue_keys,
        check_venue_matrix_covers_every_pair_in_order,
        check_venue_status_agrees_with_the_matrix,
        check_venue_unlisted_invalid_and_odd_are_unknown,
    ),
    "slip_reader": (
        check_identity,
        check_slip_reading_record,
        check_slip_reading_is_text_only,
        check_slip_repeat_read_changes_nothing,
        check_slip_unreadable_images_give_nothing,
    ),
}
