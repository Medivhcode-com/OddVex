"""Calculator endpoints: thin wrappers over :mod:`oddvex_api.quant` that show their working."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..dollar_view.deps import DollarViewDep
from ..dollar_view.verify import verified
from ..errors import ERROR_RESPONSES
from ..provenance.deps import ProvBuildDep, checked
from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from ..quant import ProbabilityStatus, QuantError
from ..quant.calculators import (
    CLV_OUTPUTS,
    EV_OUTPUTS,
    NO_VIG_OUTPUTS,
    PARLAY_OUTPUTS,
)
from ..schemas import DollarsOut, OddsFormatIn, OddsValue, PriceOut, dollars_field, dollars_out

router = APIRouter(prefix="/quant", tags=["quant"], responses=ERROR_RESPONSES)

EV_CAVEAT = (
    "EV depends entirely on the win probability you enter. OddVex does not estimate that "
    "probability and does not claim any predictive edge."
)


def _computable[**P, R](route: Callable[P, R]) -> Callable[P, R]:
    """Any arithmetic error left in a calculation is a 422 in the error envelope, not a
    500: the inputs are bounded, so this is a backstop."""

    @functools.wraps(route)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return route(*args, **kwargs)
        except ArithmeticError as exc:
            raise QuantError("These inputs cannot be computed", code="not_computable") from exc

    return wrapper


# -------------------------------------------------------------------- convert
class ConvertRequest(BaseModel):
    odds: OddsValue = Field(examples=[-110, "+150", 2.5, "5/2"])
    odds_format: OddsFormatIn = "american"


class ConvertResponse(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One price per answer.")}

    price: PriceOut = Field(json_schema_extra=number("derived", "calc.convert"))
    dollars: DollarsOut | None = dollars_field("price", "dollars.calc_convert")
    steps: list[str]
    provenance: ProvenanceOut | None = None


@router.post(
    "/convert",
    response_model=ConvertResponse,
    operation_id="quant_convert",
    summary="Convert a price between American, decimal and fractional",
)
@_computable
def quant_convert(
    body: ConvertRequest, prov: ProvBuildDep, dollars: DollarViewDep
) -> ConvertResponse:
    c = prov.carrier()
    request = body.model_dump(mode="json")
    out = c.calc("calc.convert", request=request, bind={"price": "price"})
    restated = (
        c.calc("dollars.calc_convert", request=request, bind={"dollars": "price"})
        if dollars.on
        else None
    )
    response = ConvertResponse(
        price=PriceOut(**out["price"]),
        dollars=dollars_out(restated["price"]) if restated else None,
        steps=out["steps"],
    )
    return verified(dollars, checked(prov, c.seal(response)))


# --------------------------------------------------------------------- no-vig
class NoVigRequest(BaseModel):
    odds: list[OddsValue] = Field(
        min_length=2,
        max_length=20,
        description="Every outcome of one market.",
        examples=[[-110, -110]],
    )
    odds_format: OddsFormatIn = "american"
    labels: list[str] | None = Field(default=None, description="Optional outcome names.")


_NO_VIG = number("derived", "calc.no_vig")


class NoVigOutcomeOut(BaseModel):
    model_config = {"json_schema_extra": subjects("label")}

    label: str
    price: PriceOut = Field(json_schema_extra=number("entered", "calc.no_vig"))
    implied_probability: float = Field(json_schema_extra=_NO_VIG)
    no_vig_probability: float = Field(json_schema_extra=_NO_VIG)
    fair_price: PriceOut = Field(
        description="The price with the margin removed.", json_schema_extra=_NO_VIG
    )
    dollars: DollarsOut | None = dollars_field("price", "dollars.calc_no_vig")
    fair_price_dollars: DollarsOut | None = dollars_field("fair_price", "dollars.calc_no_vig")


class NoVigResponse(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One market per answer.")}

    outcomes: list[NoVigOutcomeOut]
    overround: float = Field(
        description="Sum of implied probabilities minus 1.", json_schema_extra=_NO_VIG
    )
    hold: float = Field(description="1 - 1/sum(implied probabilities).", json_schema_extra=_NO_VIG)
    method: Literal["multiplicative"]
    steps: list[str]
    provenance: ProvenanceOut | None = None


@router.post(
    "/no-vig",
    response_model=NoVigResponse,
    operation_id="quant_no_vig",
    summary="Remove the bookmaker margin from an n-way market (proportional method)",
)
@_computable
def quant_no_vig(body: NoVigRequest, prov: ProvBuildDep, dollars: DollarViewDep) -> NoVigResponse:
    c = prov.carrier()
    request = body.model_dump(mode="json")
    bound = [path for path in NO_VIG_OUTPUTS if path != "steps"]
    out = c.calc("calc.no_vig", request=request, bind={p: p for p in bound})
    columns = [
        out[f"outcomes[*].{name}"]
        for name in ("label", "price", "implied_probability", "no_vig_probability", "fair_price")
    ]
    restated = (
        c.calc(
            "dollars.calc_no_vig",
            request=request,
            bind={
                "outcomes[*].dollars": "prices",
                "outcomes[*].fair_price_dollars": "fair_prices",
            },
        )
        if dollars.on
        else None
    )
    response = NoVigResponse(
        outcomes=[
            NoVigOutcomeOut(
                label=label,
                price=PriceOut(**price),
                implied_probability=implied,
                no_vig_probability=fair,
                fair_price=PriceOut(**fair_price),
                dollars=dollars_out(restated["prices"][i]) if restated else None,
                fair_price_dollars=(dollars_out(restated["fair_prices"][i]) if restated else None),
            )
            for i, (label, price, implied, fair, fair_price) in enumerate(
                zip(*columns, strict=True)
            )
        ],
        overround=out["overround"],
        hold=out["hold"],
        method="multiplicative",
        steps=out["steps"],
    )
    return verified(dollars, checked(prov, c.seal(response)))


# ------------------------------------------------------------------------- EV
class EVRequest(BaseModel):
    odds: OddsValue = Field(examples=["+150"])
    odds_format: OddsFormatIn = "american"
    win_probability: float = Field(
        description="Your own estimate, strictly between 0 and 1.", examples=[0.45]
    )
    stake: float = Field(default=1.0, gt=0, le=1_000_000)


_EV = number("derived", "calc.ev")
_EV_ENTERED = number("entered", "calc.ev")


class EVResponse(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One price per answer.")}

    price: PriceOut = Field(json_schema_extra=_EV_ENTERED)
    dollars: DollarsOut | None = dollars_field("price", "dollars.calc_ev")
    win_probability: float = Field(json_schema_extra=_EV_ENTERED)
    stake: float = Field(json_schema_extra=_EV_ENTERED)
    ev_per_unit: float = Field(
        description="Expected profit per 1 unit staked.", json_schema_extra=_EV
    )
    ev_percent: float = Field(json_schema_extra=_EV)
    expected_profit: float = Field(
        description="Expected profit for the stake given.", json_schema_extra=_EV
    )
    breakeven_probability: float = Field(json_schema_extra=_EV)
    edge: float = Field(
        description="win_probability - breakeven_probability.", json_schema_extra=_EV
    )
    steps: list[str]
    caveat: str
    provenance: ProvenanceOut | None = None


@router.post(
    "/ev",
    response_model=EVResponse,
    operation_id="quant_ev",
    summary="Expected value of a price for a win probability you supply",
)
@_computable
def quant_ev(body: EVRequest, prov: ProvBuildDep, dollars: DollarViewDep) -> EVResponse:
    c = prov.carrier()
    request = body.model_dump(mode="json")
    bound = [path for path in EV_OUTPUTS if path != "steps"]
    out = c.calc("calc.ev", request=request, bind={p: p for p in bound})
    restated = (
        c.calc("dollars.calc_ev", request=request, bind={"dollars": "price"})
        if dollars.on
        else None
    )
    response = EVResponse(
        price=PriceOut(**out["price"]),
        dollars=dollars_out(restated["price"]) if restated else None,
        **{path: out[path] for path in bound if path != "price"},
        steps=out["steps"],
        caveat=EV_CAVEAT,
    )
    return verified(dollars, checked(prov, c.seal(response)))


# --------------------------------------------------------------------- parlay
class ParlayLegIn(BaseModel):
    odds: OddsValue
    odds_format: OddsFormatIn = "american"
    label: str | None = Field(default=None, max_length=200)
    event_id: str | None = Field(
        default=None,
        max_length=64,
        description="Legs sharing an event_id are treated as correlated.",
    )
    win_probability: float | None = Field(default=None, description="Optional, in (0, 1).")
    result: Literal["pending", "won", "push", "void"] = Field(
        default="pending", description="Pushed and void legs drop out of the parlay."
    )


class ParlayRequest(BaseModel):
    legs: list[ParlayLegIn] = Field(min_length=1, max_length=20)
    stake: float | None = Field(default=None, gt=0, le=1_000_000)


_PARLAY = number("derived", "calc.parlay")
_PARLAY_ENTERED = number("entered", "calc.parlay")


class ParlayLegOut(BaseModel):
    model_config = {"json_schema_extra": subjects("label", "counted")}

    label: str
    price: PriceOut = Field(json_schema_extra=_PARLAY_ENTERED)
    result: str
    event_id: str | None = None
    counted: bool = Field(description="False when the leg pushed or was voided.")
    dollars: DollarsOut | None = dollars_field("price", "dollars.calc_parlay")


class ParlayResponse(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One parlay per answer.")}

    legs: list[ParlayLegOut]
    combined_price: PriceOut | None = Field(
        description="Null when every leg pushed or was voided (the stake is returned).",
        json_schema_extra=_PARLAY,
    )
    combined_price_dollars: DollarsOut | None = dollars_field(
        "combined_price", "dollars.calc_parlay"
    )
    combined_decimal: float = Field(json_schema_extra=_PARLAY)
    active_legs: int = Field(json_schema_extra=_PARLAY)
    dropped_legs: int = Field(json_schema_extra=_PARLAY)
    stake: float | None = Field(default=None, json_schema_extra=_PARLAY_ENTERED)
    payout: float | None = Field(default=None, json_schema_extra=_PARLAY)
    profit: float | None = Field(default=None, json_schema_extra=_PARLAY)
    combined_probability: float | None = Field(
        json_schema_extra=_PARLAY,
        description=(
            "Only computed when every active leg has a win probability and the active legs "
            "are from distinct known events (a single active leg needs no `event_id`). "
            "Assumes independence. `probability_status` says why it is null."
        ),
    )
    probability_status: ProbabilityStatus = Field(
        description=(
            "Why `combined_probability` is or is not there, as a fixed value a client can "
            "map to its own wording. `computed`: every active leg had a `win_probability` "
            "and the active legs are from distinct known events, so the probabilities were "
            "multiplied (assumes independence). A single active leg has nothing to be "
            "correlated with, so it counts as distinct with or without an `event_id`. "
            "`needs_leg_probabilities`: the same holds for the events, but at least one "
            "active leg has no `win_probability`. `same_event_legs`: two or more active "
            "legs share an `event_id`, so their results are correlated. `unverified_legs`: "
            "there are several active legs and at least one has no `event_id`, so "
            "independence cannot be checked. `no_active_legs`: every leg pushed or was voided. "
            "`combined_probability` is a number only for `computed` and null for every other "
            "value. Precedence when several apply: `no_active_legs`, then `same_event_legs`, "
            "then `unverified_legs`, then `needs_leg_probabilities`, then `computed`."
        )
    )
    probability_note: str = Field(
        description=(
            "The same reason as a sentence, kept for older clients. New clients should "
            "choose their wording from `probability_status`."
        )
    )
    correlation_warnings: list[str] = Field(
        description=(
            "One sentence per reason the legs may be correlated: an `event_id` shared by "
            "several active legs, or active legs without an `event_id`. Empty otherwise."
        )
    )
    steps: list[str] = Field(
        description=(
            "The worked calculation, one line per step: each leg, the combined decimal, the "
            "payout when a stake was given, and the combined probability only when one was "
            "computed (`probability_status` is `computed`)."
        )
    )
    provenance: ProvenanceOut | None = None


@router.post(
    "/parlay",
    response_model=ParlayResponse,
    operation_id="quant_parlay",
    summary="Combined parlay price and payout",
)
@_computable
def quant_parlay(body: ParlayRequest, prov: ProvBuildDep, dollars: DollarViewDep) -> ParlayResponse:
    c = prov.carrier()
    request = body.model_dump(mode="json")
    bound = [path for path in PARLAY_OUTPUTS if path not in _PARLAY_TEXT]
    out = c.calc("calc.parlay", request=request, bind={p: p for p in bound})
    restated = (
        c.calc(
            "dollars.calc_parlay",
            request=request,
            bind={"legs[*].dollars": "legs", "combined_price_dollars": "combined"},
        )
        if dollars.on
        else None
    )
    combined = out["combined_price"]
    response = ParlayResponse(
        legs=[
            ParlayLegOut(
                label=label,
                price=PriceOut(**price),
                result=leg.result,
                event_id=leg.event_id,
                counted=counted,
                dollars=dollars_out(restated["legs"][i]) if restated else None,
            )
            for i, (leg, label, price, counted) in enumerate(
                zip(
                    body.legs,
                    out["legs[*].label"],
                    out["legs[*].price"],
                    out["legs[*].counted"],
                    strict=True,
                )
            )
        ],
        combined_price=PriceOut(**combined) if combined is not None else None,
        combined_price_dollars=dollars_out(restated["combined"]) if restated else None,
        **{path: out[path] for path in PARLAY_OUTPUTS if path not in _PARLAY_BUILT},
    )
    return verified(dollars, checked(prov, c.seal(response)))


#: Outputs of ``calc.parlay`` that are text, not bound paths of the response.
_PARLAY_TEXT = ("probability_status", "probability_note", "correlation_warnings", "steps")
#: Outputs the response takes apart above.
_PARLAY_BUILT = ("legs[*].label", "legs[*].counted", "legs[*].price", "combined_price")


# ------------------------------------------------------------------------ CLV
class CLVRequest(BaseModel):
    odds: OddsValue = Field(description="The price you took.")
    closing_odds: OddsValue = Field(description="Closing price of the same selection.")
    closing_opposite_odds: OddsValue | None = Field(
        default=None,
        description="Closing price of the other side of a two-way market (enables no-vig CLV).",
    )
    odds_format: OddsFormatIn = "american"


_CLV = number("derived", "calc.clv")
_CLV_ENTERED = number("entered", "calc.clv")


class CLVResponse(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One price per answer.")}

    price: PriceOut = Field(json_schema_extra=_CLV_ENTERED)
    dollars: DollarsOut | None = dollars_field("price", "dollars.calc_clv")
    closing_price: PriceOut = Field(json_schema_extra=_CLV_ENTERED)
    closing_price_dollars: DollarsOut | None = dollars_field("closing_price", "dollars.calc_clv")
    clv: float = Field(
        description="decimal_taken / decimal_closing - 1, as a fraction.", json_schema_extra=_CLV
    )
    clv_percent: float = Field(json_schema_extra=_CLV)
    beat_close: bool
    closing_no_vig_probability: float | None = Field(default=None, json_schema_extra=_CLV)
    no_vig_probability_delta: float | None = Field(
        default=None,
        description="No-vig closing probability minus the implied probability of your price.",
        json_schema_extra=_CLV,
    )
    ev_at_close_percent: float | None = Field(
        default=None,
        description="EV% of your price if the no-vig close were the true probability.",
        json_schema_extra=_CLV,
    )
    steps: list[str]
    provenance: ProvenanceOut | None = None


@router.post(
    "/clv",
    response_model=CLVResponse,
    operation_id="quant_clv",
    summary="Closing line value of a price against the close",
)
@_computable
def quant_clv(body: CLVRequest, prov: ProvBuildDep, dollars: DollarViewDep) -> CLVResponse:
    c = prov.carrier()
    request = body.model_dump(mode="json")
    bound = [path for path in CLV_OUTPUTS if path not in ("steps", "beat_close")]
    out = c.calc("calc.clv", request=request, bind={p: p for p in bound})
    restated = (
        c.calc(
            "dollars.calc_clv",
            request=request,
            bind={"dollars": "price", "closing_price_dollars": "closing_price"},
        )
        if dollars.on
        else None
    )
    response = CLVResponse(
        price=PriceOut(**out["price"]),
        dollars=dollars_out(restated["price"]) if restated else None,
        closing_price=PriceOut(**out["closing_price"]),
        closing_price_dollars=dollars_out(restated["closing_price"]) if restated else None,
        **{path: out[path] for path in bound if path not in ("price", "closing_price")},
        beat_close=out["beat_close"],
        steps=out["steps"],
    )
    return verified(dollars, checked(prov, c.seal(response)))
