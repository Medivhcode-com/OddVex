"""Schemas shared by several route groups."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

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


class MessageOut(BaseModel):
    message: str
