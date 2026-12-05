"""The guard every feed is handed out in.

``registry.py`` wraps each provider (the fixture, the one that knows nothing, and any
licensed provider added later) in the guard of its kind. The guard is the one place
where two rules are enforced for every provider:

1. **What goes in.** Every key goes through ``clean_key``, every state through
   ``normalize_state`` and every date through ``clean_date``. A value that is not a key,
   a state or a date is answered here with the feed's "unknown" and never reaches the
   provider, so a lookup cannot raise, and a provider cannot be asked about something
   malformed. A date the caller leaves out is fixed here, once, from the provider's
   clock, and passed on: the provider and the guard judge the answer on the same day,
   even when the clock passes midnight during the call.
2. **What comes out.** Every record is validated again against its model, so a record
   built without validation (``model_construct``, ``model_copy(update=...)``, a nested
   record built that way) is held to the same rules as one built normally: provenance,
   the caps the models carry (120 players and 40 stats a player in a box score), and the
   size limit of every field (``common.Bound``: text length and no control characters,
   integer ranges, finite floats, decimals kept with a fixed number of places, plain
   dates and UTC times, a score of 0 to 999). The consumer gets the validated copy, in
   which every value has its bounded form. The answer must also be of the right type,
   under the right provider name, about the subject that was asked for, within the list
   caps of ``common.py``, without
   two answers to one question, (state catalog, venue status) known only for a state or
   a venue the provider lists, (exchange) a quote or a fee schedule only of a contract
   the provider knows and of that contract's venue, and a fee schedule in force on the
   date. A provider that raises a pydantic ``ValidationError`` while building its answer
   has broken the contract as well. In every such case the guard raises
   ``FeedContractError``: the answer is refused whole, never cut short or passed on.

The cost is one ``model_dump`` and one ``model_validate`` per record, O(size of the
answer); the consumer gets the validated copy, and the provider's own object is dropped.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from datetime import UTC, date, datetime
from typing import Any

from pydantic import ValidationError

from ..base import ProviderHealth
from .box_scores import BoxScore, BoxScoreProvider
from .common import (
    MAX_CONTRACTS,
    MAX_RULES,
    MAX_STATE_MARKETS,
    MAX_STATUS_RECORDS,
    MAX_VENUES,
    US_STATE_CODES,
    FeedContractError,
    FeedProvider,
    FeedRecord,
    clean_date,
    clean_key,
    normalize_state,
)
from .exchange import ContractQuote, ExchangeContract, ExchangeProvider, ExchangeVenue, FeeSchedule
from .house_rules import HouseRule, HouseRulesProvider
from .lineups import LineupNewsProvider, LineupStatus
from .slip_reader import (
    MAX_SLIP_IMAGE_BYTES,
    SLIP_MEDIA_TYPES,
    SlipReaderProvider,
    SlipReading,
)
from .state_catalog import StateBookEntry, StateCatalogProvider, StateMarketEntry
from .venue_status import VenueLegalStatusProvider, VenueStateStatus


class _Guard[P: FeedProvider]:
    def __init__(self, inner: P) -> None:
        self._inner = inner
        self.name = inner.name
        self.data_mode = inner.data_mode

    def now(self) -> datetime:
        return self._inner.now()

    def health(self) -> ProviderHealth:
        return self._inner.health()

    def _day(self, on_date: object) -> date | None:
        """The date a dated lookup is about: ``on_date`` when the caller gave one (``None``
        when what it gave is not a date), else the UTC date of the provider's clock, read
        once for the whole call."""
        if on_date is None:
            return self.now().astimezone(UTC).date()
        return clean_date(on_date)

    # ------------------------------------------------------------- checks
    def _refuse(self, method: str, why: str) -> FeedContractError:
        return FeedContractError(f"{self.name}.{method}: {why}")

    def _ask[T](self, method: str, call: Callable[..., T], *arguments: Any) -> T:
        """The provider's answer; a record it could not build is a breach of the contract."""
        try:
            return call(*arguments)
        except ValidationError as error:
            raise self._refuse(method, f"the provider built an invalid record: {error}") from None

    def _record[R: FeedRecord](self, method: str, value: Any, model: type[R]) -> R:
        if type(value) is not model:
            raise self._refuse(method, f"expected {model.__name__}, got {type(value).__name__}")
        try:
            # A record built without validation is validated here, nested records too.
            checked = model.model_validate(value.model_dump(warnings=False))
        except (ValidationError, ValueError, TypeError, AttributeError, ArithmeticError) as error:
            raise self._refuse(method, f"an invalid {model.__name__}: {error}") from None
        if checked.provider != self.name:
            raise self._refuse(method, f"a record of provider {checked.provider!r}")
        return checked

    def _records[R: FeedRecord](self, method: str, value: Any, model: type[R], cap: int) -> list[R]:
        if not isinstance(value, list):
            raise self._refuse(method, f"expected a list, got {type(value).__name__}")
        if len(value) > cap:
            raise self._refuse(method, f"{len(value)} rows, more than the cap of {cap}")
        return [self._record(method, item, model) for item in value]

    def _expect(self, method: str, condition: bool, why: str) -> None:
        if not condition:
            raise self._refuse(method, why)

    def _distinct(self, method: str, keys: Iterable[Hashable], what: str) -> None:
        seen: set[Hashable] = set()
        for key in keys:
            if key in seen:
                raise self._refuse(method, f"two rows for one {what}: {key!r}")
            seen.add(key)


class GuardedLineups(_Guard[LineupNewsProvider]):
    def list_status(self, event_id: str) -> list[LineupStatus]:
        event = clean_key(event_id)
        if event is None:
            return []
        method = "list_status"
        rows = self._records(
            method,
            self._ask(method, self._inner.list_status, event),
            LineupStatus,
            MAX_STATUS_RECORDS,
        )
        self._expect(method, all(r.event_id == event for r in rows), "a row of another event")
        # Two rows for one subject and kind would each differ from the other in the
        # archive, which would then store both on every capture.
        self._distinct(method, ((r.team_id, r.player_id, r.kind) for r in rows), "subject and kind")
        return rows


class GuardedBoxScores(_Guard[BoxScoreProvider]):
    def get_box_score(self, event_id: str) -> BoxScore | None:
        event = clean_key(event_id)
        if event is None:
            return None
        method = "get_box_score"
        found = self._ask(method, self._inner.get_box_score, event)
        if found is None:
            return None
        # Validating the record again holds it to the model's caps: at most
        # MAX_BOX_SCORE_PLAYERS players and MAX_PLAYER_STATS stats a player.
        box = self._record(method, found, BoxScore)
        self._expect(method, box.event_id == event, "a box score of another event")
        return box


class GuardedHouseRules(_Guard[HouseRulesProvider]):
    def list_rules(
        self,
        sportsbook_key: str,
        league: str,
        market: str,
        state: str | None = None,
        on_date: date | None = None,
    ) -> list[HouseRule]:
        book, league_key, market_key = (
            clean_key(sportsbook_key),
            clean_key(league),
            clean_key(market),
        )
        if book is None or league_key is None or market_key is None:
            return []
        code: str | None = None
        if state is not None:
            # A value that is not a state is not "no state given".
            code = normalize_state(state)
            if code is None:
                return []
        day = self._day(on_date)
        if day is None:
            return []
        method = "list_rules"
        rows = self._records(
            method,
            self._ask(method, self._inner.list_rules, book, league_key, market_key, code, day),
            HouseRule,
            MAX_RULES,
        )
        for row in rows:
            self._expect(
                method,
                (row.sportsbook_key, row.league, row.market) == (book, league_key, market_key),
                "a rule of another sportsbook, league or market",
            )
            self._expect(method, row.state in (None, code), "a rule of another state")
            self._expect(method, row.in_force_on(day), "a rule that is not in force on the date")
        self._distinct(method, (row.topic for row in rows), "topic")
        return rows


class GuardedStateCatalog(_Guard[StateCatalogProvider]):
    """Besides the checks of every guard: a known answer (a market row, a market status, a
    book status) is accepted only for a state ``list_states`` lists, as the contract says.
    A provider that answers "approved" or "licensed" for a state it does not list is
    refused, never passed on (hard rule 6)."""

    def list_states(self) -> list[str]:
        method = "list_states"
        states = self._ask(method, self._inner.list_states)
        self._expect(method, isinstance(states, list), "expected a list")
        self._expect(
            method,
            all(isinstance(s, str) and normalize_state(s) == s for s in states),
            "a value that is not a state code",
        )
        self._distinct(method, states, "state")
        return list(states)

    def _listed(self, method: str, code: str) -> None:
        self._expect(method, code in self.list_states(), "a known answer for a state not listed")

    def list_markets(self, state: str | None) -> list[StateMarketEntry]:
        code = normalize_state(state)
        if code is None:
            return []
        method = "list_markets"
        rows = self._records(
            method,
            self._ask(method, self._inner.list_markets, code),
            StateMarketEntry,
            MAX_STATE_MARKETS,
        )
        self._expect(
            method,
            all(row.is_known and row.state == code for row in rows),
            "a row of another state or without a status",
        )
        self._distinct(method, ((row.league, row.market) for row in rows), "league and market")
        if rows:
            self._listed(method, code)
        return rows

    def get_market_status(self, state: str | None, league: str, market: str) -> StateMarketEntry:
        code, league_key, market_key = normalize_state(state), clean_key(league), clean_key(market)
        if code is None or league_key is None or market_key is None:
            return StateMarketEntry.unknown(
                self.name, self.now(), state=code, league=league_key, market=market_key
            )
        method = "get_market_status"
        row = self._record(
            method,
            self._ask(method, self._inner.get_market_status, code, league_key, market_key),
            StateMarketEntry,
        )
        self._expect(
            method,
            (row.state, row.league, row.market) == (code, league_key, market_key),
            "an answer about another state or market",
        )
        if row.is_known:
            self._listed(method, code)
        return row

    def get_book_status(self, state: str | None, sportsbook_key: str) -> StateBookEntry:
        code, book = normalize_state(state), clean_key(sportsbook_key)
        if code is None or book is None:
            return StateBookEntry.unknown(self.name, self.now(), state=code, sportsbook_key=book)
        method = "get_book_status"
        row = self._record(
            method, self._ask(method, self._inner.get_book_status, code, book), StateBookEntry
        )
        self._expect(
            method,
            (row.state, row.sportsbook_key) == (code, book),
            "an answer about another state or sportsbook",
        )
        if row.is_known:
            self._listed(method, code)
        return row


class GuardedExchange(_Guard[ExchangeProvider]):
    def list_venues(self) -> list[ExchangeVenue]:
        method = "list_venues"
        rows = self._records(
            method, self._ask(method, self._inner.list_venues), ExchangeVenue, MAX_VENUES
        )
        self._distinct(method, (row.key for row in rows), "venue")
        return rows

    def list_contracts(self, event_id: str, venue_key: str | None = None) -> list[ExchangeContract]:
        event = clean_key(event_id)
        if event is None:
            return []
        venue: str | None = None
        if venue_key is not None:
            venue = clean_key(venue_key)
            if venue is None:
                return []
        method = "list_contracts"
        rows = self._records(
            method,
            self._ask(method, self._inner.list_contracts, event, venue),
            ExchangeContract,
            MAX_CONTRACTS,
        )
        for row in rows:
            # A contract matched to nothing has no event (the model enforces it, and the
            # record has just been validated again), so this one comparison also refuses
            # an unmatched contract.
            self._expect(
                method,
                row.event_id == event,
                "a contract of another event or matched to no event",
            )
            self._expect(
                method, venue is None or row.venue_key == venue, "a contract of another venue"
            )
        self._distinct(method, (row.contract_id for row in rows), "contract")
        return rows

    def get_contract(self, contract_id: str) -> ExchangeContract | None:
        key = clean_key(contract_id)
        method = "get_contract"
        found = None if key is None else self._ask(method, self._inner.get_contract, key)
        if found is None:
            return None
        row = self._record(method, found, ExchangeContract)
        self._expect(method, row.contract_id == key, "another contract")
        return row

    def get_quote(self, contract_id: str) -> ContractQuote | None:
        """Besides the checks of every guard: a quote only of a contract the provider
        knows, and of that contract's venue. The contract is looked up first (one more
        call); a contract the provider does not know has no quote."""
        key = clean_key(contract_id)
        contract = None if key is None else self.get_contract(key)
        if contract is None:
            return None
        method = "get_quote"
        found = self._ask(method, self._inner.get_quote, contract.contract_id)
        if found is None:
            return None
        row = self._record(method, found, ContractQuote)
        self._expect(method, row.contract_id == contract.contract_id, "a quote of another contract")
        self._expect(
            method,
            row.venue_key == contract.venue_key,
            "a quote of another venue than the contract's",
        )
        return row

    def get_fee_schedule(self, contract_id: str, on_date: date | None = None) -> FeeSchedule | None:
        """Besides the checks of every guard: a fee schedule only of a contract the
        provider knows, of that contract's venue, in force on the date. The contract is
        looked up first (one more call), so a contract that leaves the provider's window
        while the call runs gives ``None``, never a refusal; the date is fixed once and
        passed on."""
        key, day = clean_key(contract_id), self._day(on_date)
        contract = None if key is None or day is None else self.get_contract(key)
        if contract is None or day is None:
            return None
        method = "get_fee_schedule"
        found = self._ask(method, self._inner.get_fee_schedule, contract.contract_id, day)
        if found is None:
            return None
        row = self._record(method, found, FeeSchedule)
        self._expect(
            method, row.effective_from <= day, "a fee schedule that is not in force on the date"
        )
        self._expect(
            method,
            row.venue_key == contract.venue_key,
            "a fee schedule of another venue than the contract's",
        )
        return row


class GuardedVenueStatus(_Guard[VenueLegalStatusProvider]):
    def list_venue_keys(self) -> list[str]:
        method = "list_venue_keys"
        keys = self._ask(method, self._inner.list_venue_keys)
        self._expect(method, isinstance(keys, list), "expected a list")
        self._expect(method, len(keys) <= MAX_VENUES, f"more than {MAX_VENUES} venues")
        self._expect(
            method, all(clean_key(key) == key for key in keys), "a value that is not a key"
        )
        self._distinct(method, keys, "venue")
        return list(keys)

    def get_status(self, venue_key: str, state: str | None) -> VenueStateStatus:
        venue, code = clean_key(venue_key), normalize_state(state)
        if venue is None or code is None:
            return VenueStateStatus.unknown(self.name, self.now(), venue_key=venue, state=code)
        method = "get_status"
        row = self._record(
            method, self._ask(method, self._inner.get_status, venue, code), VenueStateStatus
        )
        self._expect(
            method,
            (row.venue_key, row.state) == (venue, code),
            "an answer about another venue or state",
        )
        if row.is_known:
            # As the state catalog with its states (hard rule 6): a venue the registry
            # does not list is unknown.
            self._expect(
                method, venue in self.list_venue_keys(), "a known answer for a venue not listed"
            )
        return row

    def status_matrix(self) -> list[VenueStateStatus]:
        method = "status_matrix"
        keys = self.list_venue_keys()
        rows = self._records(
            method,
            self._ask(method, self._inner.status_matrix),
            VenueStateStatus,
            MAX_VENUES * len(US_STATE_CODES),
        )
        expected = [(key, state) for key in keys for state in US_STATE_CODES]
        self._expect(
            method,
            [(row.venue_key, row.state) for row in rows] == expected,
            "the matrix is not every venue and every state, in venue then state order",
        )
        return rows


class GuardedSlipReader(_Guard[SlipReaderProvider]):
    def read_slip(self, image: bytes, media_type: str) -> SlipReading | None:
        if (
            not isinstance(image, bytes)
            or not 1 <= len(image) <= MAX_SLIP_IMAGE_BYTES
            or media_type not in SLIP_MEDIA_TYPES
        ):
            return None
        method = "read_slip"
        found = self._ask(method, self._inner.read_slip, image, media_type)
        if found is None:
            return None
        # Validating the record again holds it to the model's caps: at most
        # MAX_SLIP_LINES lines of MAX_SLIP_LINE_CHARS characters, no control characters.
        reading = self._record(method, found, SlipReading)
        self._expect(method, reading.media_type == media_type, "a reading of another media type")
        return reading
