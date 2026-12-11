"""Schemas shared by several route groups."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from .provenance.schemas import number, subjects
from .quant import parse_odds
from .quant.calculators import user_odds
from .quant.odds import price_formats

DataMode = Literal["synthetic", "replay"]


_MEMBER = number("price_member")


class PriceOut(BaseModel):
    """One price in every display format."""

    american: int = Field(examples=[-110], json_schema_extra=_MEMBER)
    decimal: float = Field(examples=[1.9091], json_schema_extra=_MEMBER)
    fractional: str = Field(examples=["10/11"])
    implied_probability: float = Field(
        description="1/decimal. Includes the bookmaker margin.",
        examples=[0.52381],
        json_schema_extra=_MEMBER,
    )


def price_out(decimal_odds: Decimal | float | int | str) -> PriceOut:
    """The only constructor of :class:`PriceOut` from a price (``quant.odds.price_formats``)."""
    return PriceOut(**price_formats(decimal_odds))  # type: ignore[arg-type]


def price_from_american(american: int) -> PriceOut:
    return price_out(parse_odds("american", american))


OddsFormatIn = Literal["american", "decimal", "fractional"]
#: A price as typed by a user: -110, 2.5, "+150" or "5/2".
OddsValue = float | str


def odds_to_decimal(value: float | str, odds_format: str) -> Decimal:
    """Normalise a user-supplied price to decimal odds (raises ``QuantError``)."""
    return user_odds(value, odds_format)


# ------------------------------------------------------------- Dollar View (F06)
_DOLLARS = number("dollars_member")

DollarsBasis = Literal["consensus", "entered_prices", "entered_probability"]
CannotPrice = Literal[
    "thin_consensus",
    "not_compared",
    "no_fair_price",
    "not_kept",
    "probability_out_of_range",
    "price_out_of_range",
]


class DollarsOut(BaseModel):
    """One price restated per $100 risked (Dollar View, F06), computed by the server.

    `won` is the profit on $100 if the bet wins. `cost` is the expected cost per $100 if the
    fair probability were the true one: positive when the price pays less than the fair
    price, negative when it pays more. The fair price is an estimate (a consensus of
    sportsbooks, or what the user entered), not a prediction. Every amount is exact
    arithmetic rounded once, half up, to the cent. When `cannot_price` is set, `fair_won`,
    `cost` and `fair_probability` are null; `fair_books`, `fair_basis` and `fair_as_of`
    still say which fair price was looked for (null when there is none)."""

    risked: float = Field(
        description="Always 100: the amounts are per $100 risked.", json_schema_extra=_DOLLARS
    )
    won: float | None = Field(
        description=(
            "Profit on $100 at this price. Null only when the price is not above even "
            "(`price_out_of_range`) or, for a fair price, when it cannot be priced."
        ),
        json_schema_extra=_DOLLARS,
    )
    fair_won: float | None = Field(
        description="Profit on $100 at the fair price.", json_schema_extra=_DOLLARS
    )
    cost: float | None = Field(
        description=(
            "Expected cost per $100 at this price against the fair price: 100 x (1 - p x "
            "decimal price). Negative when the price pays more than the fair price."
        ),
        json_schema_extra=_DOLLARS,
    )
    fair_probability: float | None = Field(
        description=(
            "The fair probability, as the answer prints it (6 places where the screen rounds "
            "it). The amounts are computed from its exact value: on the calculators the "
            "unrounded figure (the no-vig calculator's fair price, the product of a parlay's "
            "entered probabilities), on the board screens the consensus as printed."
        ),
        json_schema_extra=_DOLLARS,
    )
    fair_books: int | None = Field(
        description="Sportsbooks in the consensus estimate; null for an entered fair price.",
        json_schema_extra=_DOLLARS,
    )
    fair_basis: DollarsBasis | None = Field(
        description=(
            "`consensus`: the mean no-vig probability of the compared sportsbooks, a "
            "consensus estimate. `entered_prices`: the no-vig probability of the prices "
            "entered. `entered_probability`: the win probability entered. Null when there "
            "is no fair price."
        )
    )
    fair_as_of: datetime | None = Field(
        description=(
            "When the quotes behind a consensus estimate were judged; never later than the "
            "answer's `as_of`. Null for an entered fair price."
        )
    )
    cannot_price: CannotPrice | None = Field(
        description=(
            "Why no cost is given: `thin_consensus` (fewer than 2 sportsbooks), "
            "`not_compared` (a stale, suspended or off-line quote is not compared), "
            "`no_fair_price`, `not_kept` (a tracked bet: Dollar View does not compare it with "
            "a placement-time consensus), `probability_out_of_range` (the fair probability "
            "is 0 or 1, or its fair price is longer than decimal 9999999999.999999), "
            "`price_out_of_range` (not above decimal 1.0, or longer than that bound). "
            "Null when the cost is given."
        )
    )


def dollars_out(value: dict[str, Any] | None) -> DollarsOut | None:
    """The member of a ``dollars.*`` output, or ``None``."""
    return DollarsOut(**value) if value is not None else None


def _absent(value: object) -> bool:
    return value is None


def dollars_field(restates: str, *methods: str, stored: bool = False) -> Any:
    """A Dollar View member (F06) beside the price at ``restates`` (a sibling field name):
    present only in an answer to a request with ``dollar_view=true`` while the feature is
    on, and then present wherever that price is. Declared so that provenance binds it only
    for such a request, and so that ``dollar_view.verify`` and the schema tests find it."""
    return Field(
        default=None,
        exclude_if=_absent,
        description=(
            f"Dollar View: `{restates}` restated per $100 risked. Only with "
            "`dollar_view=true` while the feature is on."
        ),
        json_schema_extra={
            **number("derived", *methods, stored=stored, requested="dollar_view"),
            "x-oddvex-restates": restates,
        },
    )


class SportsbookRef(BaseModel):
    key: str
    name: str


class TeamRef(BaseModel):
    id: str
    name: str
    abbreviation: str


class BestPriceOut(BaseModel):
    """The best available price for one side and the sportsbook offering it."""

    model_config = {"json_schema_extra": subjects("sportsbook.key")}

    price: PriceOut = Field(
        json_schema_extra=number("derived", "odds.best_moneyline", "prop.best_prices")
    )
    sportsbook: SportsbookRef
    dollars: DollarsOut | None = dollars_field(
        "price", "dollars.best_moneyline", "dollars.prop_offers"
    )


class MessageOut(BaseModel):
    message: str
