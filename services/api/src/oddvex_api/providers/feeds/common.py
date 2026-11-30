"""What the six data feeds share: the record every feed returns, the provider every feed
extends, the one rule for a key, the one rule for a state, and the size caps.

Every record extends :class:`~oddvex_api.providers.base.ProviderRecord` (``provider``,
``provider_id``, ``fetched_at``) with where the fact was published (``source``,
``source_ref``) and when (``as_of``). A record validates itself, so a bad record from
any provider is refused when it is built, not when it is shown.
"""

from __future__ import annotations

import re
import types
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Context, Decimal, Inexact, InvalidOperation
from typing import (
    Annotated,
    Any,
    ClassVar,
    Literal,
    Protocol,
    Self,
    Union,
    get_args,
    get_origin,
    runtime_checkable,
)

import annotated_types
from pydantic import BaseModel, ConfigDict, GetCoreSchemaHandler, model_validator
from pydantic_core import CoreSchema, core_schema

from ..base import MAX_CLOCK_SKEW_SECONDS, ProviderHealth, ProviderRecord

# ---------------------------------------------------------------------- keys
#: Ids and keys are at most this long: the width of the id columns of the snapshot
#: archive (P0.1), so any record can be stored without being cut.
MAX_KEY_LENGTH = 64
MAX_PROVIDER_NAME_LENGTH = 40
MAX_PROVIDER_ID_LENGTH = 200
MAX_SOURCE_LENGTH = 120
MAX_SOURCE_REF_LENGTH = 300
MAX_PARAPHRASE_LENGTH = 280

_KEY_PATTERN = r"^[A-Za-z0-9_.:\-]{1,64}$"
_KEY = re.compile(_KEY_PATTERN)


# -------------------------------------------------------------- field bounds
# Every field a provider fills has a size limit, and the record enforces it when it is
# validated, so the guard (which validates every record again) enforces it for every
# provider. A field's type says its limit: it carries one of the bounds below, or it is a
# choice of fixed words (``Literal``), a list or map with a length cap whose items are
# bounded, or a nested model whose own fields are bounded. ``unbounded_fields`` checks
# this, and a record model with a field it cannot vouch for is refused when the class is
# defined: a field added later without a limit fails at import, not in production.

#: Characters no text field holds: the C0 and C1 control characters. JSON writes each of
#: U+0000 to U+001F as a 6-byte escape, more than any other character costs; refusing them
#: keeps every character within 4 bytes in memory, 4 bytes as the API sends JSON and
#: 12 bytes as ``json.dumps`` escapes it by default. (A lone surrogate, the other
#: character UTF-8 cannot carry, is already refused by pydantic.)
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f]")


class Bound:
    """The size limit of one kind of field. ``base`` is the Python type it bounds. Each
    subclass builds the field's whole validation and hands back a value of exactly
    ``base`` (never a subclass that could carry more); ``unbounded_fields`` refuses a
    field that carries anything beside its bound, which could loosen it."""

    base: ClassVar[type]

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:  # pragma: no cover - every subclass defines it
        raise NotImplementedError


def _printable(value: str) -> str:
    if _CONTROL.search(value):
        raise ValueError("text holds no control characters")
    return value


@dataclass(frozen=True)
class TextBound(Bound):
    """Text of ``min_length`` to ``max_length`` characters without control characters,
    matching ``pattern`` when one is given, and one of ``choices`` when they are given."""

    base: ClassVar[type] = str
    max_length: int
    min_length: int = 1
    pattern: str | None = None
    choices: frozenset[str] | None = None
    #: The error when the text is not one of ``choices``.
    not_a_choice: str = "not one of the values allowed"

    def _check(self, value: str) -> str:
        value = _printable(value)
        if self.choices is not None and value not in self.choices:
            raise ValueError(self.not_a_choice)
        return value

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(
            self._check,
            core_schema.str_schema(
                min_length=self.min_length, max_length=self.max_length, pattern=self.pattern
            ),
        )


@dataclass(frozen=True)
class IntBound(Bound):
    """A whole number from ``ge`` to ``le``."""

    base: ClassVar[type] = int
    ge: int
    le: int

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.int_schema(ge=self.ge, le=self.le)


@dataclass(frozen=True)
class FloatBound(Bound):
    """A finite float: 8 bytes, at most 24 characters of JSON. Infinity and NaN are
    refused (the API's JSON encoder refuses them too)."""

    base: ClassVar[type] = float

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.float_schema(allow_inf_nan=False)


@dataclass(frozen=True)
class DecimalBound(Bound):
    """A decimal number within its bounds (``gt`` or ``ge``, and ``lt`` or ``le``; both
    sides are required) with at most ``places`` decimal places. The value is kept with
    exactly ``places`` places: ``0.5``, ``0.50000`` and ``0.5`` followed by a million zeros
    are all kept as ``0.5000`` (for 4 places), so a number's size never depends on how the
    provider wrote it, and a negative zero is kept as zero. The value itself is never
    rounded: a fifth non-zero place is refused."""

    base: ClassVar[type] = Decimal
    places: int
    gt: Decimal | None = None
    ge: Decimal | None = None
    lt: Decimal | None = None
    le: Decimal | None = None

    def __post_init__(self) -> None:
        if (self.gt is None) == (self.ge is None) or (self.lt is None) == (self.le is None):
            raise TypeError("a decimal bound has one lower and one upper bound")

    def _keep(self, value: Decimal) -> Decimal:
        # The most digits a value within the bounds has with ``places`` decimal places.
        widest = max(abs(b) for b in (self.gt, self.ge, self.lt, self.le) if b is not None)
        digits = len(str(int(widest))) + self.places
        try:
            kept = value.quantize(
                Decimal(1).scaleb(-self.places),
                context=Context(prec=digits, traps=[Inexact, InvalidOperation]),
            )
        except ArithmeticError:
            raise ValueError(f"a number with at most {self.places} decimal places") from None
        return kept.copy_abs() if kept.is_zero() else kept

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(
            self._keep,
            core_schema.decimal_schema(
                allow_inf_nan=False,
                gt=self.gt,
                ge=self.ge,
                lt=self.lt,
                le=self.le,
                decimal_places=self.places,
            ),
        )


def _plain_date(value: date) -> date:
    return date(value.year, value.month, value.day)


@dataclass(frozen=True)
class DateBound(Bound):
    """A calendar date, kept as a plain ``date``."""

    base: ClassVar[type] = date

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(_plain_date, core_schema.date_schema())


def _utc(value: datetime) -> datetime:
    try:
        moment = value.astimezone(UTC)
    except (OverflowError, ValueError):
        raise ValueError("a time that cannot be written in UTC") from None
    return datetime(
        moment.year,
        moment.month,
        moment.day,
        moment.hour,
        moment.minute,
        moment.second,
        moment.microsecond,
        tzinfo=UTC,
    )


@dataclass(frozen=True)
class InstantBound(Bound):
    """A time with a time zone, kept as a plain ``datetime`` in UTC (the same instant;
    the provider's time-zone object is not kept)."""

    base: ClassVar[type] = datetime

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(
            _utc, core_schema.datetime_schema(tz_constraint="aware")
        )


def unbounded_fields(model: type[BaseModel]) -> list[str]:
    """The fields of ``model``, and of the models nested in it, whose size the model does
    not limit (see the bounds above). Empty for every record model of the package."""
    found: list[str] = []
    for name, field in model.model_fields.items():
        where = f"{model.__name__}.{name}"
        nested = _unbounded(field.annotation, field.metadata, where)
        found.extend(nested)
    return found


def _unbounded(annotation: Any, metadata: Sequence[Any], where: str) -> list[str]:
    origin = get_origin(annotation)
    if origin is Annotated:
        base, *extra = get_args(annotation)
        return _unbounded(base, [*metadata, *extra], where)
    if origin is Union or origin is types.UnionType:
        return [
            path
            for arm in get_args(annotation)
            if arm is not type(None)
            for path in _unbounded(arm, metadata, where)
        ]
    if origin is Literal:
        words = all(type(choice) is str for choice in get_args(annotation))
        return [] if words and not metadata else [where]
    # Exactly one bound and nothing else: another constraint or validator next to it
    # could loosen the bound or change the value after it.
    if any(isinstance(item, Bound) for item in metadata):
        bound = metadata[0]
        return [] if len(metadata) == 1 and bound.base is annotation else [where]
    if origin is list or origin is dict:
        if len(metadata) != 1 or not isinstance(metadata[0], annotated_types.MaxLen):
            return [where]
        return [path for arg in get_args(annotation) for path in _unbounded(arg, [], where)]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel) and not metadata:
        return unbounded_fields(annotation)
    return [where]


def require_bounded(model: type[BaseModel]) -> None:
    """Refuse a record model with a field whose size it does not limit."""
    unbounded = unbounded_fields(model)
    if unbounded:
        raise TypeError(f"fields without a size limit: {', '.join(unbounded)}")


#: An id or key in a record: 1 to 64 letters, digits, ``_``, ``.``, ``:`` or ``-``.
Key = Annotated[str, TextBound(MAX_KEY_LENGTH, pattern=_KEY_PATTERN)]
#: The free-text fields shared by several records.
ProviderName = Annotated[str, TextBound(MAX_PROVIDER_NAME_LENGTH)]
ProviderId = Annotated[str, TextBound(MAX_PROVIDER_ID_LENGTH)]
SourceName = Annotated[str, TextBound(MAX_SOURCE_LENGTH)]
SourceRef = Annotated[str, TextBound(MAX_SOURCE_REF_LENGTH)]
#: A paraphrase (a rule's detail, a contract's resolution note), never the source's text.
Paraphrase = Annotated[str, TextBound(MAX_PARAPHRASE_LENGTH)]
Day = Annotated[date, DateBound()]
Instant = Annotated[datetime, InstantBound()]
Finite = Annotated[float, FloatBound()]


def clean_key(value: object) -> str | None:
    """``value`` when it is a key, else ``None``.

    The single rule for every id and key a caller passes to a feed (event, player, team,
    sportsbook, league, market, venue, contract). Nothing is trimmed or folded: a value
    that is not a key as it stands is not looked up, and the answer is the feed's
    "unknown". A lookup never raises because of the key it was given.
    """
    if isinstance(value, str) and _KEY.fullmatch(value):
        return value
    return None


# -------------------------------------------------------------------- states
#: The 50 states and the District of Columbia, by postal code, in alphabetical order.
US_STATE_CODES: tuple[str, ...] = (
    "AK", "AL", "AR", "AZ", "CA", "CO", "CT", "DC", "DE", "FL", "GA", "HI", "IA", "ID", "IL",
    "IN", "KS", "KY", "LA", "MA", "MD", "ME", "MI", "MN", "MO", "MS", "MT", "NC", "ND", "NE",
    "NH", "NJ", "NM", "NV", "NY", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
    "VA", "VT", "WA", "WI", "WV", "WY",
)  # fmt: skip
_STATES = frozenset(US_STATE_CODES)


def normalize_state(value: object) -> str | None:
    """The state code for ``value`` (trimmed, upper-cased), or ``None`` when it is not one
    of the 51 codes. The single rule for every ``state`` a caller passes to a feed."""
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    return code if code in _STATES else None


def clean_date(value: object) -> date | None:
    """``value`` when it is a calendar date, else ``None``.

    The single rule for every date a caller passes to a feed (``on_date``). A
    ``datetime`` is not a date here (it would compare with neither a date nor a time
    zone), nor is a string or a number: the answer is the feed's "unknown".
    """
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return None


#: A state in a record: one of the 51 codes, in upper case.
StateCode = Annotated[
    str,
    TextBound(
        2,
        min_length=2,
        pattern=r"^[A-Z]{2}$",
        choices=_STATES,
        not_a_choice="state is one of the 51 state codes, in upper case",
    ),
]


# ---------------------------------------------------------------------- caps
# The most one call may return. A provider that returns more has broken the contract and
# the guard (``guard.py``) refuses the answer; nothing is cut short silently.
#: Status records of one event.
MAX_STATUS_RECORDS = 200
#: Players in one box score, and stats of one player.
MAX_BOX_SCORE_PLAYERS = 120
MAX_PLAYER_STATS = 40
#: House rules of one lookup (one sportsbook, league and market).
MAX_RULES = 50
#: Market rows of one state.
MAX_STATE_MARKETS = 2000
#: Contracts of one event.
MAX_CONTRACTS = 500
#: Venues, so a status matrix holds at most 50 x 51 = 2,550 records.
MAX_VENUES = 50


class FeedContractError(RuntimeError):
    """A provider returned something the contract of its feed does not allow (too many
    rows, a record of another subject, two answers for one question). The answer is
    refused whole: a consumer gets this error, never a wrong or shortened answer."""


# -------------------------------------------------------------------- record
class FeedRecord(ProviderRecord):
    """One fact from a feed, with where it was obtained and where it was published.

    - ``provider``, ``provider_id``, ``fetched_at``: who supplied the record to OddVex,
      its id there, and when OddVex obtained it (as on every provider record).
    - ``source``: who published the fact (a team, a regulator, a sportsbook's rules, an
      exchange). ``source_ref``: a document id or section. Never text copied from the
      source.
    - ``as_of``: when the source reported the fact or when it was last checked against
      the source ("last checked" on a screen is this time).

    A record whose ``is_known`` is false says "nothing is known" and carries none of the
    three.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: ProviderName
    provider_id: ProviderId
    fetched_at: Instant
    source: SourceName | None = None
    source_ref: SourceRef | None = None
    as_of: Instant | None = None

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        # Every record model: a field without a size limit is refused here, at import.
        require_bounded(cls)

    @property
    def is_known(self) -> bool:
        """False only for the "unknown" answer of a state-dependent lookup."""
        return True

    @model_validator(mode="after")
    def _provenance_is_honest(self) -> Self:
        if self.is_known:
            if self.source is None or self.as_of is None:
                raise ValueError("a known record names its source and its as-of time")
            if self.as_of - self.fetched_at > timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
                raise ValueError("as_of is after the time the record was fetched")
        elif self.source is not None or self.source_ref is not None or self.as_of is not None:
            raise ValueError("an unknown record has no source, reference or as-of time")
        return self


require_bounded(FeedRecord)


def unknown_id(provider: str, what: str, *keys: str | None) -> str:
    """The ``provider_id`` of an "unknown" answer: it names the question, not a record."""
    return ":".join([provider, "unknown", what, *(key or "-" for key in keys)])


# ------------------------------------------------------------------ provider
@runtime_checkable
class FeedProvider(Protocol):
    """What every feed interface extends. Read-only: no feed places a wager, signs in to
    a sportsbook or exchange account, or moves money."""

    #: Stamped on every record as ``provider``. At most 40 characters.
    name: str
    #: ``"synthetic"`` for the fixtures, ``"none"`` for the provider that knows nothing.
    #: An API response echoes the sports provider's ``data_mode``, never a feed's.
    data_mode: str

    def now(self) -> datetime: ...

    def health(self) -> ProviderHealth: ...
