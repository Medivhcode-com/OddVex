"""Exchange contract prices and fees: event contracts listed on exchange venues.

Read-only (hard rule 1): the interface lists venues and contracts and reads quotes and
fee schedules. It has no order, account or balance method, and none may be added.

Turning a price and a fee into odds is not done here. That is a calculation for F40 in
``quant/``; this module only says exactly what the numbers mean so that the calculation
has one answer.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Protocol, Self, runtime_checkable

from pydantic import model_validator

from .common import (
    Day,
    DecimalBound,
    FeedProvider,
    FeedRecord,
    Finite,
    Instant,
    Key,
    Paraphrase,
    SourceName,
    TextBound,
)

ContractStatus = Literal["open", "halted", "closed", "settled"]
ContractMatch = Literal["exact", "uncertain", "none"]
FeeFormula = Literal[
    "none", "flat_per_contract", "rate_of_profit", "rate_of_price_times_complement"
]
FeeRounding = Literal["none", "up_to_cent_per_contract", "up_to_cent_per_order"]

#: A price in dollars for a contract that pays 1 dollar: strictly between 0 and 1, to at
#: most four decimal places (a hundredth of a cent), kept with exactly four.
Price = Annotated[Decimal, DecimalBound(4, gt=Decimal(0), lt=Decimal(1))]


class ExchangeVenue(FeedRecord):
    key: Key
    name: Annotated[str, TextBound(80)]


class ExchangeContract(FeedRecord):
    """One yes/no contract: it pays 1 dollar when its outcome happens and nothing
    otherwise.

    ``match`` says how the contract relates to a sportsbook market OddVex knows (hard
    rule 3: a consumer prices or compares only ``exact``):

    - ``exact``: the contract resolves as ``outcome_key`` of ``market`` of ``event_id``
      does (with ``line`` and ``player_id`` where the market has them).
    - ``uncertain``: it is about ``event_id``, but its terms differ or could not be
      confirmed (see ``resolution_note``). A consumer says it cannot price it.
    - ``none``: it is not tied to an event OddVex knows.
    """

    contract_id: Key
    venue_key: Key
    title: Annotated[str, TextBound(200)]
    status: ContractStatus
    event_id: Key | None = None
    market: Key | None = None
    outcome_key: Key | None = None
    #: The line of a spread, total or player-prop contract; ``None`` for a moneyline.
    line: Finite | None = None
    #: The player of a player-prop contract.
    player_id: Key | None = None
    match: ContractMatch
    closes_at: Instant | None = None
    resolution_source: SourceName | None = None
    #: A paraphrase of how the contract resolves, never the venue's text.
    resolution_note: Paraphrase | None = None

    @model_validator(mode="after")
    def _match_fits_the_keys(self) -> Self:
        if self.match == "exact":
            if self.event_id is None or self.market is None or self.outcome_key is None:
                raise ValueError("an exact match names its event, market and outcome")
        elif self.match == "uncertain":
            if self.event_id is None:
                raise ValueError("an uncertain match names the event it is about")
        elif any(
            value is not None
            for value in (self.event_id, self.market, self.outcome_key, self.line, self.player_id)
        ):
            raise ValueError("a contract without a match names no event, market or outcome")
        return self


class ContractQuote(FeedRecord):
    """The current prices of the yes side of one contract, in dollars.

    ``yes_bid``: the highest price a buyer is offering. ``yes_ask``: the lowest price a
    seller is asking, which is what a taker pays to buy one contract now.
    ``last_trade``: the price of the latest trade. Each is ``None`` when the venue shows
    none; a quote has at least one of them.
    """

    contract_id: Key
    venue_key: Key
    yes_bid: Price | None = None
    yes_ask: Price | None = None
    last_trade: Price | None = None

    @model_validator(mode="after")
    def _prices_are_ordered(self) -> Self:
        if self.yes_bid is None and self.yes_ask is None and self.last_trade is None:
            raise ValueError("a quote has at least one price")
        if self.yes_bid is not None and self.yes_ask is not None and self.yes_bid > self.yes_ask:
            raise ValueError("the bid is at most the ask")
        return self


class FeeSchedule(FeedRecord):
    """The published fee a taker pays to buy one contract at price ``P`` dollars.

    ``formula`` (``C`` is the number of contracts in the order):

    - ``none``: no fee.
    - ``flat_per_contract``: ``flat_fee`` dollars per contract, charged at purchase.
    - ``rate_of_price_times_complement``: ``rate x P x (1 - P)`` per contract, charged at
      purchase.
    - ``rate_of_profit``: ``rate x (1 - P)`` per contract, charged only if the contract
      pays out.

    ``rounding``:

    - ``none``: the fee is charged as computed.
    - ``up_to_cent_per_contract``: the fee of each contract is rounded up to the next
      whole cent, then multiplied by ``C``.
    - ``up_to_cent_per_order``: the fee of the whole order (per-contract fee x ``C``) is
      rounded up to the next whole cent. For one contract the two are the same.

    A venue whose taker fee these cannot express (it differs by order size or by
    membership, or follows another formula) has no schedule here: the provider answers
    ``None`` and a consumer says it cannot price after fees. Maker fees are not covered.
    """

    venue_key: Key
    formula: FeeFormula
    #: From 0 to 1, at most six decimal places, kept with exactly six.
    rate: Annotated[Decimal, DecimalBound(6, ge=Decimal(0), le=Decimal(1))] | None = None
    #: Dollars, strictly between 0 and 1, at most four decimal places, kept with exactly four.
    flat_fee: Annotated[Decimal, DecimalBound(4, gt=Decimal(0), lt=Decimal(1))] | None = None
    rounding: FeeRounding
    effective_from: Day

    @model_validator(mode="after")
    def _formula_has_its_number(self) -> Self:
        needs_rate = self.formula in ("rate_of_profit", "rate_of_price_times_complement")
        if needs_rate != (self.rate is not None):
            raise ValueError("a rate formula has a rate and no other formula has one")
        if (self.formula == "flat_per_contract") != (self.flat_fee is not None):
            raise ValueError("the flat formula has a flat fee and no other formula has one")
        if self.formula == "none" and self.rounding != "none":
            raise ValueError("no fee, no rounding")
        return self


@runtime_checkable
class ExchangeProvider(FeedProvider, Protocol):
    """Event contracts on exchange venues: listings, quotes and published fees."""

    def list_venues(self) -> list[ExchangeVenue]:
        """The venues the provider covers, at most 50. Unknown looks like ``[]``."""
        ...

    def list_contracts(self, event_id: str, venue_key: str | None = None) -> list[ExchangeContract]:
        """The contracts about one event (``match`` is ``exact`` or ``uncertain``), at
        most 500; with ``venue_key``, those of that venue only.

        Unknown looks like ``[]``: no contract is known for the event. There is no
        listing without an event.
        """
        ...

    def get_contract(self, contract_id: str) -> ExchangeContract | None:
        """One contract by id, or ``None`` when it is not known."""
        ...

    def get_quote(self, contract_id: str) -> ContractQuote | None:
        """The current quote, or ``None``: the contract is not known, is not trading or
        shows no price. A consumer then says it cannot price the contract."""
        ...

    def get_fee_schedule(self, contract_id: str, on_date: date | None = None) -> FeeSchedule | None:
        """The taker fee schedule that applies to the contract on ``on_date`` (default:
        the provider's date today), or ``None`` when it is not known or cannot be
        expressed. A consumer then says it cannot price after fees."""
        ...
