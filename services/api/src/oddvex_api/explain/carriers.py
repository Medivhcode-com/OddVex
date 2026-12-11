"""The carrier models an explanation can name (F07): every model that can hold a
``provenance`` member, by class name, the name ``seal()`` writes into ``provenance.carrier``.

Derived from P0.2's :class:`CarrierModel` subclasses, so a carrier that a later item adds
is explainable without an entry here (a test checks every carrier of the published schema
is found). The one list of carriers.
"""

from __future__ import annotations

import functools

from pydantic import BaseModel

from ..provenance.bindings import is_carrier
from ..provenance.schemas import CarrierModel


def _subclasses(cls: type) -> list[type]:
    found: list[type] = []
    pending: list[type] = [cls]
    while pending:
        sub: type
        for sub in pending.pop().__subclasses__():
            found.append(sub)
            pending.append(sub)
    return found


@functools.cache
def carrier_models() -> dict[str, type[BaseModel]]:
    """Class name -> carrier model. Read after the application's schema modules are
    imported (at the first explanation)."""
    found: dict[str, type[BaseModel]] = {}
    for model in _subclasses(CarrierModel):
        if issubclass(model, BaseModel) and is_carrier(model):
            if model.__name__ in found and found[model.__name__] is not model:
                raise RuntimeError(f"two carrier models are named {model.__name__}")
            found[model.__name__] = model
    return found
