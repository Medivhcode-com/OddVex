"""P0.2: ``seal`` refuses anything less than complete, verified provenance.

Each failure of ``carrier.seal`` raises ``ProvenanceIncomplete`` (500
``provenance_incomplete``) or ``ProvenanceTooLarge`` (422); through a route that is the
answer to a provenance request, while the same request without the parameter is today's 200.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import Field

from oddvex_api.api.quant_routes import ConvertResponse
from oddvex_api.provenance.collector import (
    Collector,
    Out,
    ProvenanceIncomplete,
    ProvenanceTooLarge,
)
from oddvex_api.provenance.schemas import CarrierModel, ProvenanceOut, number
from oddvex_api.schemas import PriceOut

from .provenance_support import set_flag_on

NOW = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
REQUEST = {"odds": "+150", "odds_format": "american"}
STEPS = ["working"]


def _carrier(limit: int | None = None) -> Any:
    collector = Collector(NOW) if limit is None else Collector(NOW, limit=limit)
    return collector.carrier()


def _model(out: Out, american: int | None = None) -> ConvertResponse:
    price = dict(out["price"])
    if american is not None:
        price["american"] = american
    return ConvertResponse(price=PriceOut(**price), steps=STEPS)


def test_a_complete_carrier_seals() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    sealed = c.seal(_model(out))
    assert sealed.provenance is not None
    assert sealed.provenance.fields["price"].call == 0


def _refused(c: Any, model: Any, reason: str) -> None:
    with pytest.raises(ProvenanceIncomplete) as caught:
        c.seal(model)
    assert reason in caught.value.reason


def test_a_bound_path_without_an_entry_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST)
    _refused(c, _model(out), "no entry")


def test_a_value_that_differs_from_its_call_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    _refused(c, _model(out, american=151), "differs")


def test_a_method_not_declared_for_the_path_is_refused() -> None:
    c = _carrier()
    out = c.calc(
        "calc.ev",
        request={**REQUEST, "win_probability": 0.5, "stake": 1.0},
        bind={"price": "price"},
    )
    _refused(c, _model(out), "not declared")


def test_an_unregistered_version_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    c.calls[0] = c.calls[0].model_copy(update={"version": 99})
    _refused(c, _model(out), "unregistered")


def test_an_unused_call_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    c.calc("odds.stale_after", clock=_clock())
    _refused(c, _model(out), "a call no field uses")


def test_an_unused_input_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    c.inputs["extra"] = [1]
    _refused(c, _model(out), "an input no call uses")


def test_one_input_name_never_holds_two_values() -> None:
    c = _carrier()
    c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    with pytest.raises(ProvenanceIncomplete):
        c.calc("calc.convert", request={**REQUEST, "odds": "+151"})


def test_a_link_to_a_call_that_is_not_stored_is_refused() -> None:
    c = _carrier()
    c.calc("calc.convert", request=REQUEST)
    earlier = Out({"request": REQUEST})
    earlier.index = 0  # call 0, a per-request method
    out = c.calc("calc.convert", links={"request": (earlier, "request")}, bind={"price": "price"})
    _refused(c, _model(out), "link")


def test_a_marker_on_a_field_that_is_not_stored_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST)
    c.mark("price", "method_not_recorded")
    _refused(c, _model(out), "not stored")


def test_a_path_that_is_not_bound_is_refused() -> None:
    c = _carrier()
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price", "steps": "steps"})
    _refused(c, _model(out), "not a bound path")


def _clock(now: datetime = NOW) -> dict[str, Any]:
    return {
        "now": now.isoformat().replace("+00:00", "Z"),
        "threshold_status": "upcoming",
        "stale_after_seconds": 900,
        "score_updated_at": None,
    }


class Threshold(CarrierModel):
    """A carrier with one bound number, for the clock rule."""

    stale_after_seconds: int = Field(json_schema_extra=number("setting", "odds.stale_after"))
    provenance: ProvenanceOut | None = None


def test_a_clock_other_than_the_as_of_time_is_refused() -> None:
    bind = {"stale_after_seconds": "stale_after_seconds"}
    c = _carrier()
    c.calc("odds.stale_after", clock=_clock(), bind=bind)
    assert c.seal(Threshold(stale_after_seconds=900)).provenance is not None
    c = _carrier()
    c.calc("odds.stale_after", clock=_clock(datetime(2026, 3, 14, 19, 0, tzinfo=UTC)), bind=bind)
    _refused(c, Threshold(stale_after_seconds=900), "as_of differs")


def test_the_budget_refuses_above_the_cap() -> None:
    c = _carrier(limit=100)
    out = c.calc("calc.convert", request=REQUEST, bind={"price": "price"})
    with pytest.raises(ProvenanceTooLarge):
        c.seal(_model(out))


# ----------------------------------------------------------------- the route
def test_a_builder_that_fills_a_bound_path_from_elsewhere_answers_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The calculator route builds its price from somewhere other than the method's
    output: with provenance the answer is 500 ``provenance_incomplete``, never a body whose
    provenance does not explain it; without the parameter it is the plain 200."""
    from oddvex_api.api import quant_routes

    class Shifted(PriceOut):
        def __init__(self, **data: Any) -> None:
            super().__init__(**{**data, "american": data["american"] + 1})

    set_flag_on(client)
    monkeypatch.setattr(quant_routes, "PriceOut", Shifted)
    plain = client.post("/v1/quant/convert", json=REQUEST)
    assert plain.status_code == 200
    refused = client.post("/v1/quant/convert", json=REQUEST, params={"provenance": "true"})
    assert refused.status_code == 500
    assert refused.json()["error"]["code"] == "provenance_incomplete"
