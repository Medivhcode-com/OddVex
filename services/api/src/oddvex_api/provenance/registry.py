"""The registry of named, versioned calculations (P0.2).

Every number the odds, value, prop, tracker and calculator routes show is the output of a
:class:`Method` run through :func:`run`. A method is a pure function of plain JSON data
(``quant``); its id and version name it in provenance, and its test vectors and digests
(``tests/provenance_data``) pin what each version computes. An unknown id or version raises
:class:`UnknownMethod`: nothing falls back to another version.
"""

from __future__ import annotations

import decimal
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


class UnknownMethod(LookupError):
    """No method is registered under this id and version."""


@dataclass(frozen=True, slots=True)
class Method:
    id: str
    version: int
    fn: Callable[..., Mapping[str, Any]]
    #: Data inputs by name: recorded once each in a provenance object's ``inputs``. Every
    #: other keyword argument is an ``arg`` (a JSON scalar recorded with the call).
    inputs: tuple[str, ...]
    #: Named outputs, in the order the function returns them.
    outputs: tuple[str, ...]
    #: One plain technical sentence.
    summary: str
    #: Seeded input generator for the version's digest; draws only through ``rng.random()``.
    sample: Callable[[random.Random], dict[str, Any]]
    #: Written to a database row: no version of it is ever removed.
    stored: bool = False

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


REGISTRY: dict[tuple[str, int], Method] = {}
#: The version new computations use: the highest registered.
CURRENT: dict[str, int] = {}

#: Python's default decimal context. Every run uses it, whatever the caller's context.
_CONTEXT = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_EVEN)


def register(method: Method) -> Method:
    key = (method.id, method.version)
    if key in REGISTRY:
        raise ValueError(f"{method.ref} is already registered")
    REGISTRY[key] = method
    CURRENT[method.id] = max(CURRENT.get(method.id, 0), method.version)
    return method


def get(method_id: str, version: int | None = None) -> Method:
    if version is None:
        version = CURRENT.get(method_id)
    method = REGISTRY.get((method_id, version)) if version is not None else None
    if method is None:
        raise UnknownMethod(f"{method_id}@{version}")
    return method


def run(method_id: str, version: int | None = None, /, **kwargs: Any) -> dict[str, Any]:
    """Run a method (the current version unless ``version`` is given) and return its named
    outputs, checked against the declared names."""
    method = get(method_id, version)
    with decimal.localcontext(_CONTEXT):
        out = dict(method.fn(**kwargs))
    if tuple(out) != method.outputs:
        raise RuntimeError(f"{method.ref} returned {tuple(out)}, declared {method.outputs}")
    return out
