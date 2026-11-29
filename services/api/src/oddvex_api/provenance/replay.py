"""Reproduce every number of a provenance object from the object alone (P0.2).

Imports only the registry (and through it ``quant``): no provider, database, cache or
application object. :func:`reproduce` reruns each recorded call, in order, on the recorded
inputs and the outputs of earlier calls it links to, and returns the value expected at each
path of ``fields``; :func:`extract` reads the value at a path of a response object. Both keep
one list level per ``[*]``.
"""

from __future__ import annotations

import json
from typing import Any

from . import methods as _methods  # noqa: F401  (registers every method)
from . import registry


class CannotReproduce(ValueError):
    """A field carries a marker instead of a call: no computation was recorded for it."""


def plain(value: Any) -> Any:
    """``value`` after a JSON round trip, as a client would read it."""
    return json.loads(json.dumps(value))


def same(a: Any, b: Any) -> bool:
    """Exact equality of JSON values, where ``True`` is not ``1``."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def extract(obj: Any, path: str) -> Any:
    """The value at ``path`` in ``obj``: a nested list with one level per ``[*]``, and null
    where a parent is null or absent."""

    def walk(node: Any, tokens: list[str]) -> Any:
        if not tokens:
            return node
        if not isinstance(node, dict):
            return None
        token = tokens[0]
        listed = token.endswith("[*]")
        value = node.get(token[:-3] if listed else token)
        if not listed:
            return walk(value, tokens[1:])
        if value is None:
            return None
        return [walk(item, tokens[1:]) for item in value]

    return walk(obj, path.split("."))


def calls_with_arguments(
    provenance: dict[str, Any],
) -> list[tuple[str, int, dict[str, Any], dict[str, Any]]]:
    """Each call as ``(method, version, keyword arguments, outputs)``, rerun in order."""
    done: list[tuple[str, int, dict[str, Any], dict[str, Any]]] = []
    for call in provenance["calls"]:
        kwargs = {name: provenance["inputs"][name] for name in call["inputs"]}
        for name, (index, output) in (call.get("links") or {}).items():
            kwargs[name] = done[index][3][output]
        kwargs.update(call.get("args") or {})
        outputs = registry.run(call["method"], call["version"], **kwargs)
        done.append((call["method"], call["version"], kwargs, outputs))
    return done


def reproduce(provenance: dict[str, Any]) -> dict[str, Any]:
    """The value of every path in ``fields``, recomputed from the object alone."""
    done = calls_with_arguments(provenance)
    result = {}
    for path, field in provenance["fields"].items():
        if "unrecorded" in field:
            raise CannotReproduce(f"{path}: {field['unrecorded']}")
        result[path] = plain(done[field["call"]][3][field["output"]])
    return result
