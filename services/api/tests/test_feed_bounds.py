"""P0.5 bounds on the shared server: the largest answer each guarded call can let through.

Every field a provider fills has a size limit that the record enforces when it is
validated, so the guard, which validates every record again, enforces it for every
provider (``common.Bound``; a record model with a field without one cannot be defined).
The tests below check that, then build the largest answer each guarded call allows and
measure it.

Every list is at its cap, every string as long as its model allows (once in ASCII and once
in a character CPython stores in four bytes: any character above U+FFFF makes the whole
string four bytes a character), every number and time the widest its bound allows. Every
string and time is a separate object, as a provider that parses a feed builds them. Every
record model of the package is sampled, and a test fails if a field of a sample is left
empty, short or narrow, or if a field has a type the measurement does not know, so a field
added later cannot be left out of the measurement.

The limits below are the figures in ``docs/features/p0-5.md`` ("Bounds on the shared
server"): memory is the provider's answer plus the extra peak while the guard validates
its copy (``tracemalloc``), JSON is the size of the records' ``model_dump(mode="json")``
as the API's ``JSONResponse`` encodes it (UTF-8, no spaces) and as ``json.dumps`` does by
default (ASCII escapes: a four-byte character becomes 12 bytes). Control characters, the
only characters that cost more than a four-byte one, are refused in every text field.
"""

from __future__ import annotations

import gc
import json
import tracemalloc
import types
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import Annotated, Any, Literal, Union, get_args, get_origin

import annotated_types
import pytest
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    TypeAdapter,
    ValidationError,
    create_model,
)

from oddvex_api.providers import Score
from oddvex_api.providers.base import ProviderHealth
from oddvex_api.providers.feeds import (
    MAX_BOX_SCORE_PLAYERS,
    MAX_CONTRACTS,
    MAX_PLAYER_STATS,
    MAX_STATE_MARKETS,
    MAX_STATUS_RECORDS,
    MAX_VENUES,
    US_STATE_CODES,
    BoxScore,
    ContractQuote,
    ExchangeContract,
    ExchangeVenue,
    FeedRecord,
    FeeSchedule,
    HouseRule,
    LineupStatus,
    PlayerStatLine,
    StateBookEntry,
    StateMarketEntry,
    VenueStateStatus,
    common,
    registry,
)
from oddvex_api.providers.feeds.box_scores import MAX_SCORE, ScoreBound
from oddvex_api.providers.feeds.common import (
    Bound,
    DateBound,
    DecimalBound,
    FeedContractError,
    FloatBound,
    InstantBound,
    IntBound,
    Key,
    TextBound,
    unbounded_fields,
)
from oddvex_api.providers.feeds.guard import _Guard
from oddvex_api.providers.feeds.house_rules import RuleTopic
from oddvex_api.providers.feeds.slip_reader import (
    MAX_SLIP_IMAGE_BYTES,
    MAX_SLIP_LINE_CHARS,
    MAX_SLIP_LINES,
    SlipReading,
)

from .conftest import FROZEN_NOW

#: The widths of ids and keys, and of a provider's name.
WIDTH = common.MAX_KEY_LENGTH
NAME_WIDTH = common.MAX_PROVIDER_NAME_LENGTH

NARROW = "x"
#: MATHEMATICAL BOLD SCRIPT SMALL X, U+1D4E7: four bytes in CPython and in UTF-8.
WIDE = "\U0001d4e7"
MIB = 2**20
MB = 10**6

#: Documented limits per case: (memory MiB, JSON MB as sent, JSON MB with ASCII escapes),
#: each for the four-byte case, which is the larger. ASCII answers are smaller.
LIMITS: dict[str, tuple[float, float, float]] = {
    "venue matrix (2,550 records)": (21.0, 7.5, 21.0),
    "market rows (2,000)": (20.0, 7.2, 20.0),
    "contracts (500)": (8.8, 3.0, 8.2),
    "status records (200)": (1.8, 0.7, 1.8),
    "box score (120 players x 40 stats)": (1.1, 0.5, 0.5),
    "venues (50)": (0.5, 0.2, 0.5),
    "house rules (6)": (0.1, 0.1, 0.1),
    "one book status": (0.1, 0.1, 0.1),
    "one quote": (0.1, 0.1, 0.1),
    "one fee schedule": (0.1, 0.1, 0.1),
    "slip reading (40 lines)": (0.2, 0.1, 0.2),
}

EVENT = "e" * WIDTH
BOOK = "b" * WIDTH
LEAGUE = "l" * WIDTH
MARKET = "m" * WIDTH
CONTRACT = "c" * WIDTH
VENUE = "v" * WIDTH
DAY = date(2026, 3, 14)
#: The longest finite float as JSON writes it (24 characters).
LONG_FLOAT = -1.2345678901234567e-300
#: The clock of every measured record: with microseconds, the longest time JSON writes.
MOMENT = FROZEN_NOW.replace(microsecond=123456)


def _fresh(value: str) -> str:
    """A separate copy of ``value``, as a parser builds each string of a feed."""
    return (value + "#")[:-1]


def _now() -> datetime:
    """A separate copy of the measured clock."""
    return MOMENT + timedelta(0)


def _text(length: int, char: str, tag: object = "") -> str:
    """A new string of ``length`` characters: ``tag`` (ASCII, so that no two are equal),
    then ``char``."""
    return (str(tag) + char * length)[:length]


def _key(tag: object) -> str:
    return (f"{tag}k" + "k" * WIDTH)[:WIDTH]


def _provider_name(char: str) -> str:
    return _text(NAME_WIDTH, char, "p")


def _provenance(tag: object, char: str) -> dict[str, Any]:
    return {
        "provider": _provider_name(char),
        "provider_id": _text(200, char, f"{tag}:"),
        "fetched_at": _now(),
        "source": _text(120, char, f"{tag}:"),
        "source_ref": _text(300, char, f"{tag}:"),
        "as_of": _now(),
    }


class _Answers:
    """A provider that hands back answers prepared in advance."""

    data_mode = "none"

    def __init__(self, char: str, **answers: Any) -> None:
        self.name = _provider_name(char)
        self.answers = answers

    def now(self) -> datetime:
        return MOMENT

    def health(self) -> ProviderHealth:  # pragma: no cover - not called
        raise NotImplementedError

    def __getattr__(self, method: str) -> Callable[..., Any]:
        return lambda *arguments: self.answers[method]


def _guarded(kind_name: str, char: str, **answers: Any) -> Any:
    kind = next(kind for kind in registry.FEED_KINDS if kind.name == kind_name)
    return kind.guard(_Answers(char, **answers))


# ---------------------------------------------------------------- the largest records
def _status(n: int, char: str) -> LineupStatus:
    return LineupStatus(
        **_provenance(n, char),
        event_id=_fresh(EVENT),
        team_id=_key(f"t{n}"),
        player_id=_key(f"p{n}"),
        kind=_fresh("weather"),
        status=_fresh("questionable"),
    )


def _box(char: str) -> BoxScore:
    return BoxScore(
        **_provenance("box", char),
        event_id=_fresh(EVENT),
        league=_fresh(LEAGUE),
        status=_fresh("live"),
        score=Score(home=MAX_SCORE, away=MAX_SCORE),
        period_text=_text(40, char, "q"),
        period=99,
        period_seconds_left=7200,
        players=[
            PlayerStatLine(
                player_id=_key(f"p{p}"),
                team_id=_key(f"t{p}"),
                stats={_key(f"s{p}.{s}"): LONG_FLOAT for s in range(MAX_PLAYER_STATS)},
            )
            for p in range(MAX_BOX_SCORE_PLAYERS)
        ],
    )


def _rule(topic: str, char: str) -> HouseRule:
    return HouseRule(
        **_provenance(topic, char),
        rule_id=_key(f"r{topic}"),
        sportsbook_key=_fresh(BOOK),
        league=_fresh(LEAGUE),
        market=_fresh(MARKET),
        topic=topic,
        treatment=_fresh("included"),
        detail=_text(280, char, topic),
        state=_fresh("NJ"),
        effective_from=date(2025, 8, 26),
        effective_to=date(2027, 8, 26),
        verification=_fresh("unverified"),
    )


def _market(n: int, char: str) -> StateMarketEntry:
    return StateMarketEntry(
        **_provenance(n, char),
        state=_fresh("NJ"),
        league=_key(f"l{n}"),
        market=_key(f"m{n}"),
        status=_fresh("not_approved"),
        regulator=_text(120, char, n),
        effective_from=date(2025, 8, 26),
    )


def _book(char: str) -> StateBookEntry:
    return StateBookEntry(
        **_provenance("book", char),
        state=_fresh("NJ"),
        sportsbook_key=_fresh(BOOK),
        status=_fresh("not_licensed"),
        regulator=_text(120, char, "book"),
    )


def _contract(n: int, char: str, contract_id: str | None = None) -> ExchangeContract:
    return ExchangeContract(
        **_provenance(n, char),
        contract_id=_fresh(contract_id or _key(f"c{n}")),
        venue_key=_fresh(VENUE),
        title=_text(200, char, n),
        status=_fresh("settled"),
        event_id=_fresh(EVENT),
        market=_fresh(MARKET),
        outcome_key=_key(f"o{n}"),
        line=LONG_FLOAT,
        player_id=_key(f"p{n}"),
        match=_fresh("uncertain"),
        closes_at=_now(),
        resolution_source=_text(120, char, n),
        resolution_note=_text(280, char, n),
    )


def _venue(n: int, char: str) -> ExchangeVenue:
    return ExchangeVenue(**_provenance(n, char), key=_key(f"v{n}"), name=_text(80, char, n))


def _quote(char: str) -> ContractQuote:
    return ContractQuote(
        **_provenance("quote", char),
        contract_id=_fresh(CONTRACT),
        venue_key=_fresh(VENUE),
        yes_bid=Decimal("0.1234"),
        yes_ask=Decimal("0.5678"),
        last_trade=Decimal("0.3456"),
    )


def _fee(char: str) -> FeeSchedule:
    return FeeSchedule(
        **_provenance("fee", char),
        venue_key=_fresh(VENUE),
        formula=_fresh("rate_of_price_times_complement"),
        rate=Decimal("0.123456"),
        rounding=_fresh("up_to_cent_per_contract"),
        effective_from=date(2025, 8, 26),
    )


def _venue_status(venue: str, state: str, char: str) -> VenueStateStatus:
    return VenueStateStatus(
        **_provenance(f"{venue[:3]}{state}", char),
        venue_key=_fresh(venue),
        state=_fresh(state),
        status=_fresh("under_order"),
    )


def _slip_reading(char: str) -> SlipReading:
    return SlipReading(
        **_provenance("slip", char),
        media_type="image/webp",
        lines=[_text(MAX_SLIP_LINE_CHARS, char, n) for n in range(MAX_SLIP_LINES)],
    )


VENUE_KEYS = [_key(f"v{n}") for n in range(MAX_VENUES)]


# ------------------------------------------------------------- the largest answers
#: Per case: the guarded call (built from the provider's answer) and the number of
#: records it must return.
Case = Callable[[str], tuple[Any, Callable[[Any], Any]]]

CASES: dict[str, tuple[Case, int]] = {
    "venue matrix (2,550 records)": (
        lambda char: (
            _guarded(
                "venue_status",
                char,
                list_venue_keys=VENUE_KEYS,
                status_matrix=[
                    _venue_status(venue, state, char)
                    for venue in VENUE_KEYS
                    for state in US_STATE_CODES
                ],
            ),
            lambda feed: feed.status_matrix(),
        ),
        MAX_VENUES * len(US_STATE_CODES),
    ),
    "market rows (2,000)": (
        lambda char: (
            _guarded(
                "state_catalog",
                char,
                list_states=["NJ"],
                list_markets=[_market(n, char) for n in range(MAX_STATE_MARKETS)],
            ),
            lambda feed: feed.list_markets("NJ"),
        ),
        MAX_STATE_MARKETS,
    ),
    "contracts (500)": (
        lambda char: (
            _guarded(
                "exchange",
                char,
                list_contracts=[_contract(n, char) for n in range(MAX_CONTRACTS)],
            ),
            lambda feed: feed.list_contracts(EVENT),
        ),
        MAX_CONTRACTS,
    ),
    "status records (200)": (
        lambda char: (
            _guarded(
                "lineups",
                char,
                list_status=[_status(n, char) for n in range(MAX_STATUS_RECORDS)],
            ),
            lambda feed: feed.list_status(EVENT),
        ),
        MAX_STATUS_RECORDS,
    ),
    "box score (120 players x 40 stats)": (
        lambda char: (
            _guarded("box_scores", char, get_box_score=_box(char)),
            lambda feed: feed.get_box_score(EVENT),
        ),
        1,
    ),
    "venues (50)": (
        lambda char: (
            _guarded("exchange", char, list_venues=[_venue(n, char) for n in range(MAX_VENUES)]),
            lambda feed: feed.list_venues(),
        ),
        MAX_VENUES,
    ),
    # At most one rule a topic, so six rules a lookup however high the cap of 50.
    "house rules (6)": (
        lambda char: (
            _guarded(
                "house_rules",
                char,
                list_rules=[_rule(topic, char) for topic in get_args(RuleTopic)],
            ),
            lambda feed: feed.list_rules(BOOK, LEAGUE, MARKET, "NJ", DAY),
        ),
        len(get_args(RuleTopic)),
    ),
    "one book status": (
        lambda char: (
            _guarded("state_catalog", char, list_states=["NJ"], get_book_status=_book(char)),
            lambda feed: feed.get_book_status("NJ", BOOK),
        ),
        1,
    ),
    "one quote": (
        lambda char: (
            _guarded(
                "exchange",
                char,
                get_contract=_contract(0, char, CONTRACT),
                get_quote=_quote(char),
            ),
            lambda feed: feed.get_quote(CONTRACT),
        ),
        1,
    ),
    "one fee schedule": (
        lambda char: (
            _guarded(
                "exchange",
                char,
                get_contract=_contract(0, char, CONTRACT),
                get_fee_schedule=_fee(char),
            ),
            lambda feed: feed.get_fee_schedule(CONTRACT, DAY),
        ),
        1,
    ),
    "slip reading (40 lines)": (
        lambda char: (
            _guarded("slip_reader", char, read_slip=_slip_reading(char)),
            lambda feed: feed.read_slip(b"x" * MAX_SLIP_IMAGE_BYTES, "image/webp"),
        ),
        1,
    ),
}


def _rows(answer: Any) -> list[Any]:
    return answer if isinstance(answer, list) else [answer]


def _measure(case: Case, char: str) -> tuple[int, list[Any]]:
    """Bytes held at the guard's peak: the provider's answer, plus the extra peak while
    the guard validates and returns its copy."""
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        feed, call = case(char)
        answer = tracemalloc.get_traced_memory()[0] - before
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        result = _rows(call(feed))
        peak = tracemalloc.get_traced_memory()[1] - base
    finally:
        tracemalloc.stop()
    return answer + peak, result


def _json_sizes(rows: list[Any]) -> tuple[int, int]:
    dumped = [row.model_dump(mode="json") for row in rows]
    sent = json.dumps(dumped, ensure_ascii=False, separators=(",", ":")).encode()
    return len(sent), len(json.dumps(dumped).encode())


@pytest.mark.parametrize("char", [NARROW, WIDE], ids=["ascii", "four-byte"])
@pytest.mark.parametrize("name", list(CASES))
def test_the_largest_answers_stay_within_the_documented_bounds(name: str, char: str) -> None:
    case, count = CASES[name]
    held, rows = _measure(case, char)
    sent, escaped = _json_sizes(rows)
    memory_limit, sent_limit, escaped_limit = LIMITS[name]
    print(
        f"{name} [{'ascii' if char == NARROW else 'four-byte'}]: {held / MIB:.2f} MiB held, "
        f"JSON {sent / MB:.2f} MB sent, {escaped / MB:.2f} MB escaped"
    )
    assert len(rows) == count
    assert held <= memory_limit * MIB, f"{held / MIB:.2f} MiB"
    assert sent <= sent_limit * MB, f"{sent / MB:.2f} MB"
    assert escaped <= escaped_limit * MB, f"{escaped / MB:.2f} MB"


# ------------------------------------------- the samples are the largest the models allow
#: Fields a sample cannot fill, or fill with the longest value, because of another field.
EXCLUSIVE = {
    ("FeeSchedule", "flat_fee"),  # a rate formula has no flat fee
    ("BoxScore", "status"),  # "final" (one letter longer) has no time left
    ("HouseRule", "topic"),  # one rule a topic: every topic is in the answer
}


def _leaf(annotation: Any, metadata: Sequence[Any]) -> tuple[Any, list[Any]]:
    """A field's type without ``None`` and ``Annotated``, with all of its metadata."""
    origin = get_origin(annotation)
    if origin is Annotated:
        base, *extra = get_args(annotation)
        return _leaf(base, [*metadata, *extra])
    if origin is Union or origin is types.UnionType:
        (arm,) = (arm for arm in get_args(annotation) if arm is not type(None))
        return _leaf(arm, metadata)
    return annotation, list(metadata)


def _widest_int(bound: IntBound) -> int:
    return max((bound.ge, bound.le), key=lambda end: len(str(end)))


def _check_bound(value: Any, bound: Bound, where: str, char: str) -> None:
    """``value`` is the widest value ``bound`` allows. A bound not listed here fails."""
    kind: type = type(value)
    assert kind is bound.base, f"{where} is not a plain {bound.base.__name__}"
    if isinstance(bound, TextBound):
        assert len(value) == bound.max_length, f"{where} is shorter than its limit"
        if bound.pattern is None and char == WIDE:
            assert max(map(ord, value)) > 0xFFFF, f"{where} is not stored in four bytes"
    elif isinstance(bound, IntBound):
        assert value == _widest_int(bound), f"{where} is not its widest value"
    elif isinstance(bound, FloatBound):
        assert len(json.dumps(value)) == len(json.dumps(LONG_FLOAT)), f"{where} is short"
    elif isinstance(bound, DecimalBound):
        # Written as JSON writes it: the integer digits of the widest bound, the point
        # and exactly ``places`` decimal places ("0.1234" for a price, "0.123456" for a
        # rate).
        widest = max(abs(b) for b in (bound.gt, bound.ge, bound.lt, bound.le) if b is not None)
        length = len(str(int(widest))) + 1 + bound.places
        assert len(str(value)) == length, f"{where} is not its widest value"
        assert value.as_tuple().exponent == -bound.places, where
    elif isinstance(bound, DateBound):
        pass  # every date is the same size
    elif isinstance(bound, InstantBound):
        assert value.tzinfo is UTC and value.microsecond, f"{where} is not its longest time"
    elif isinstance(bound, ScoreBound):
        assert (value.home, value.away) == (MAX_SCORE, MAX_SCORE), where
    else:
        pytest.fail(f"{where}: {type(bound).__name__} is a bound the measurement does not know")


def _check(value: Any, annotation: Any, metadata: Sequence[Any], where: str, char: str) -> None:
    """``value`` is the widest value of a field of this type. A type not listed fails."""
    kind, metadata = _leaf(annotation, metadata)
    assert value is not None, f"{where} is not filled"
    bounds = [item for item in metadata if isinstance(item, Bound)]
    caps = [item.max_length for item in metadata if isinstance(item, annotated_types.MaxLen)]
    if get_origin(kind) is Literal:
        longest = max(len(choice) for choice in get_args(kind))
        assert len(value) == longest, f"{where} is not its longest value"
    elif len(bounds) == 1:
        _check_bound(value, bounds[0], where, char)
    elif get_origin(kind) is list and len(caps) == 1:
        (item,) = get_args(kind)
        assert len(value) == caps[0], f"{where} is not at its cap"
        for entry in value:
            _check(entry, item, [], where, char)
    elif get_origin(kind) is dict and len(caps) == 1:
        key, item = get_args(kind)
        assert len(value) == caps[0], f"{where} is not at its cap"
        for name, entry in value.items():
            _check(name, key, [], f"{where} key", char)
            _check(entry, item, [], where, char)
    elif isinstance(kind, type) and issubclass(kind, BaseModel):
        _assert_widest(value, char)
    else:
        pytest.fail(f"{where}: {kind!r} is a field type the measurement does not know")


def _assert_widest(record: BaseModel, char: str) -> None:
    model = type(record).__name__
    for name, field in type(record).model_fields.items():
        if (model, name) not in EXCLUSIVE:
            _check(getattr(record, name), field.annotation, field.metadata, f"{model}.{name}", char)


def _record_models() -> set[type[FeedRecord]]:
    found: set[type[FeedRecord]] = set()
    pending = list(FeedRecord.__subclasses__())
    while pending:
        model = pending.pop()
        pending.extend(model.__subclasses__())
        if not model.__name__.startswith("_"):
            found.add(model)
    return found


@pytest.mark.parametrize("char", [NARROW, WIDE], ids=["ascii", "four-byte"])
def test_the_measured_records_fill_every_field_to_its_limit(char: str) -> None:
    samples: list[FeedRecord] = []
    for case, _count in CASES.values():
        feed, _call = case(char)
        for answer in feed._inner.answers.values():
            samples.extend(row for row in _rows(answer) if isinstance(row, FeedRecord))
    assert {type(row) for row in samples} == _record_models(), "a record model is not measured"
    for row in samples:
        _assert_widest(row, char)


# ------------------------------------------------- every field has a limit, enforced
def test_every_field_of_every_record_model_has_a_size_limit() -> None:
    models: list[type[BaseModel]] = [*_record_models(), PlayerStatLine]
    for model in models:
        assert unbounded_fields(model) == [], model.__name__


#: Field types without a size limit (or whose limit nothing enforces): a record model with
#: one of them cannot be defined.
UNBOUNDED: dict[str, Any] = {
    "an int": int,
    "a str": str,
    "a str with only a length": Annotated[str, Field(max_length=10)],
    "a float": float,
    "a decimal": Decimal,
    "a decimal with places and bounds but kept as written": Annotated[
        Decimal, Field(gt=0, lt=1, decimal_places=4)
    ],
    "a date": date,
    "a datetime": datetime,
    "an aware datetime": AwareDatetime,
    "bytes": bytes,
    "anything": Any,
    "a list without a cap": list[Key],
    "a capped list of unbounded items": Annotated[list[int], Field(max_length=3)],
    "a map without a cap": dict[Key, float],
    "a nested model with an unbounded field (the shared Score)": Score,
    "a bound of another type": Annotated[int, TextBound(5)],
    "two bounds": Annotated[str, TextBound(5), TextBound(6)],
    "a key or an int": Key | int,
    "an optional int": int | None,
    "a bound loosened by a constraint after it": Annotated[int, IntBound(0, 5), Field(le=10**9)],
    "a bound followed by a validator that changes the value": Annotated[
        str, TextBound(5), AfterValidator(lambda value: value * 1000)
    ],
    "a capped list with a second, looser cap": Annotated[
        list[Key], Field(max_length=3), Field(max_length=10**6)
    ],
    "a choice of words changed by a validator": Annotated[
        Literal["a"], AfterValidator(lambda value: value * 1000)
    ],
    "an optional key with a looser length": Annotated[Key | None, Field(max_length=10**6)],
}


@pytest.mark.parametrize("what", sorted(UNBOUNDED))
def test_a_record_model_with_a_field_without_a_limit_cannot_be_defined(what: str) -> None:
    with pytest.raises(TypeError, match="without a size limit"):
        create_model("Probe", __base__=FeedRecord, field=(UNBOUNDED[what], None))


def test_a_record_model_whose_fields_are_bounded_can_be_defined() -> None:
    probe = create_model("Probe", __base__=FeedRecord, field=(Key | None, None))
    assert unbounded_fields(probe) == []


class _OddZone(tzinfo):
    """A time zone that carries data of its own."""

    payload = "z" * 1000

    def utcoffset(self, moment: datetime | None) -> timedelta:
        return timedelta(hours=-5)

    def dst(self, moment: datetime | None) -> timedelta:
        return timedelta(0)

    def tzname(self, moment: datetime | None) -> str:
        return "odd"


class _OddDate(date):
    pass


def _check_through_the_guard(record: FeedRecord) -> FeedRecord:
    """``record`` through the guard's single check of every record (``_Guard._record``,
    which every guarded method calls on every record it returns)."""
    guard = _Guard(_Answers(NARROW))
    guard.name = record.provider
    return guard._record("probe", record, type(record))


def test_the_guard_keeps_numbers_and_times_at_their_bounded_size() -> None:
    """A price written with a million trailing zeros, a time in a time zone of the
    provider's own, a date subclass: what the guard passes on is the same value in its
    bounded form (four or six decimal places, a plain UTC datetime, a plain date)."""
    zeros = "0" * 10**6
    quote = _quote(NARROW).model_copy(
        update={
            "yes_bid": Decimal("0.1234" + zeros),
            "yes_ask": Decimal("0.5" + zeros),
            "last_trade": None,
            "fetched_at": datetime(2026, 3, 14, 14, 30, tzinfo=_OddZone()),
            "as_of": datetime(2026, 3, 14, 14, 30, tzinfo=timezone(timedelta(hours=-5))),
        }
    )
    passed = _check_through_the_guard(quote)
    assert isinstance(passed, ContractQuote)
    assert (passed.yes_bid, passed.yes_ask) == (Decimal("0.1234"), Decimal("0.5"))
    assert [str(passed.yes_bid), str(passed.yes_ask)] == ["0.1234", "0.5000"]
    for moment in (passed.fetched_at, passed.as_of):
        assert type(moment) is datetime and moment.tzinfo is UTC
        assert moment == datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
    fee = _fee(NARROW).model_copy(
        update={"rate": Decimal("0.02" + zeros), "effective_from": _OddDate(2025, 8, 26)}
    )
    passed_fee = _check_through_the_guard(fee)
    assert isinstance(passed_fee, FeeSchedule)
    assert str(passed_fee.rate) == "0.020000"
    assert type(passed_fee.effective_from) is date
    # A negative zero would be one character longer than the widest rate.
    zero = _check_through_the_guard(_with(fee, rate=Decimal("-0.0")))
    assert isinstance(zero, FeeSchedule) and str(zero.rate) == "0.000000"
    flat = FeeSchedule(
        **_provenance("flat", NARROW),
        venue_key=VENUE,
        formula="flat_per_contract",
        flat_fee=Decimal("0.02"),
        rounding="none",
        effective_from=DAY,
    ).model_copy(update={"flat_fee": Decimal("0.02" + zeros)})
    passed_flat = _check_through_the_guard(flat)
    assert isinstance(passed_flat, FeeSchedule)
    assert str(passed_flat.flat_fee) == "0.0200"


def _with(record: BaseModel, **changes: Any) -> Any:
    return record.model_copy(update=changes)


#: Answers whose numbers are beyond their limits, built without validation.
OVERSIZED: dict[str, Callable[[], FeedRecord]] = {
    "a score of 1,000": lambda: _with(_box(NARROW), score=Score(home=1000, away=0)),
    "a score of 100,000 digits": lambda: _with(
        _box(NARROW), score=Score.model_construct(home=10**10**5, away=0)
    ),
    "a negative score": lambda: _with(_box(NARROW), score=Score(home=-1, away=0)),
    "period 100": lambda: _with(_box(NARROW), period=100),
    "a stat beyond the range of a float": lambda: _with(
        _box(NARROW),
        players=[PlayerStatLine.model_construct(player_id="p", team_id="t", stats={"x": 10**400})],
    ),
    "a price with a fifth decimal place among the zeros": lambda: _with(
        _quote(NARROW), yes_bid=Decimal("0.1234" + "0" * 10**5 + "1")
    ),
    "a rate with a seventh decimal place": lambda: _with(_fee(NARROW), rate=Decimal("0.1234567")),
    "an infinite line": lambda: _with(_contract(0, NARROW), line=float("inf")),
    "a time beyond the last UTC day": lambda: _with(
        _quote(NARROW), fetched_at=datetime.max.replace(tzinfo=timezone(timedelta(hours=-5)))
    ),
}


@pytest.mark.parametrize("what", sorted(OVERSIZED))
def test_the_guard_refuses_numbers_beyond_their_limits(what: str) -> None:
    with pytest.raises(FeedContractError):
        _check_through_the_guard(OVERSIZED[what]())


def _free_text_fields(model: type[BaseModel]) -> list[str]:
    return [
        name
        for name, field in model.model_fields.items()
        if any(
            isinstance(item, TextBound) and item.pattern is None
            for item in _leaf(field.annotation, field.metadata)[1]
        )
    ]


def _samples(char: str) -> list[FeedRecord]:
    samples: list[FeedRecord] = []
    for case, _count in CASES.values():
        feed, _call = case(char)
        for answer in feed._inner.answers.values():
            samples.extend(row for row in _rows(answer)[:1] if isinstance(row, FeedRecord))
    return samples


def test_the_guard_refuses_control_characters_in_every_text_field() -> None:
    """Every free-text field of every record model, found by walking the models, refuses
    a control character, built normally and through the guard."""
    checked: set[str] = set()
    for sample in _samples(NARROW):
        model = type(sample)
        for name in _free_text_fields(model):
            if name == "provider":
                continue  # a record under another name is refused anyway; see below
            for control in ("\x00", "\n", "\x1f", "\x7f", "\x85", "\x9f"):
                value = getattr(sample, name)
                odd = value[:-2] + control + value[-1]
                with pytest.raises(ValidationError):
                    model(**{**sample.model_dump(), name: odd})
                with pytest.raises(FeedContractError):
                    _check_through_the_guard(_with(sample, **{name: odd}))
            checked.add(f"{model.__name__}.{name}")
    names = {
        f"{type(sample).__name__}.{name}"
        for sample in _samples(NARROW)
        for name in _free_text_fields(type(sample))
    }
    assert checked == {name for name in names if not name.endswith(".provider")}
    assert "BoxScore.period_text" in checked and "HouseRule.detail" in checked
    with pytest.raises(ValidationError):
        LineupStatus(**{**_status(0, NARROW).model_dump(), "provider": "p\x01"})


def test_no_character_a_text_field_accepts_costs_more_than_a_four_byte_one() -> None:
    """Why the four-byte case is the largest: of every character a text field accepts,
    none takes more than 4 bytes in memory or in UTF-8, or more than 12 bytes as
    ``json.dumps`` escapes it by default. Every character of the Basic Multilingual Plane
    is checked; every character above it takes exactly 4 and 12."""
    accepted = TypeAdapter(Annotated[str, TextBound(1)])
    widest_sent = len(json.dumps(WIDE, ensure_ascii=False).encode()) - 2
    widest_escaped = len(json.dumps(WIDE)) - 2
    assert (widest_sent, widest_escaped) == (4, 12)
    refused = 0
    for code in range(0x10000):
        if 0xD800 <= code <= 0xDFFF:
            continue  # a lone surrogate is not text; pydantic refuses it
        char = chr(code)
        try:
            accepted.validate_python(char)
        except ValidationError:
            refused += 1
            continue
        assert len(json.dumps(char, ensure_ascii=False).encode()) - 2 <= widest_sent, hex(code)
        assert len(json.dumps(char)) - 2 <= widest_escaped, hex(code)
    assert refused == 0x20 + 0x21  # U+0000 to U+001F and U+007F to U+009F
    with pytest.raises(ValidationError):
        accepted.validate_python("\ud800")
    for code in (0x10000, 0x1D4E7, 0x10FFFF):
        char = chr(code)
        assert accepted.validate_python(char) == char
        assert len(char.encode()) == 4 and len(json.dumps(char)) - 2 == 12
