"""Collecting provenance while a response is built, and checking it (P0.2).

A builder obtains every in-scope number, and each label of it, through ``carrier.calc``:
without provenance that is :func:`registry.run`; with it, the call's method, version, inputs
and outputs are also written down. ``carrier.seal(model)`` then checks every bound path of
the model against the outputs that produced it and attaches the provenance member, or
refuses: 500 ``provenance_incomplete`` (logged with the path) rather than anything less, and
422 ``provenance_too_large`` above the per-response budget. Nothing is truncated.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from ..errors import ApiError
from . import methods as _methods  # noqa: F401  (registers every method)
from . import registry
from . import tag as _tag
from .bindings import bound_paths
from .codecs import iso
from .replay import extract, plain, same
from .schemas import Marker, ProvenanceCallOut, ProvenanceFieldOut, ProvenanceOut

logger = logging.getLogger("oddvex.provenance")

#: The most provenance one response may carry, as JSON text.
MAX_PROVENANCE_BYTES = 4 * 1024 * 1024
#: The budget of the two whole-account answers, the bet summary and the analytics. They
#: carry one ``facts`` line per bet of the account, and a line is at most 1,133 B: every
#: free-text value (league 32, sportsbook 80 and market 40 characters, the column lengths)
#: made of characters JSON writes as 6 bytes each. An account at the 5,000-bet limit then
#: needs at most about 5.67 MB, so these two answers get 6 MiB and no account within the
#: limit is refused (tested).
WHOLE_ACCOUNT_PROVENANCE_BYTES = 6 * 1024 * 1024

M = TypeVar("M", bound=BaseModel)

_WHOLE_ACCOUNT = ("get_bet_summary", "get_bet_analytics")
_LIMITS = dict.fromkeys(_WHOLE_ACCOUNT, WHOLE_ACCOUNT_PROVENANCE_BYTES)
#: F05: the tax-year report carries every settled bet of the year as an input line (and
#: once more for the estimate). ``docs/features/f05.md`` gives the arithmetic: an
#: account with ordinary sportsbook names fits; one at the bet limit with the longest
#: names in the widest characters is refused (422), never truncated.
_LIMITS["get_tax_year_report"] = 6 * 1024 * 1024

#: The query parameters that make each operation's answer smaller. An operation that is
#: not listed has none; its refusal says so instead of naming a parameter.
NARROWING_PARAMETERS: dict[str, tuple[str, ...]] = {
    "list_events": ("league", "status", "date"),
    "get_event_odds": ("market",),
    "get_event_line_history": ("market",),
    "list_value": ("league", "market", "min_edge", "limit"),
    "list_props": ("league", "market"),
    "get_player_props": ("market",),
    "list_bets": ("status", "sport", "market", "sportsbook", "bet_type", "limit"),
}


def limit_for(operation: str | None) -> int:
    """The provenance budget of one answer of ``operation``, in bytes of JSON text."""
    return _LIMITS.get(operation or "", MAX_PROVENANCE_BYTES)


def hint_for(operation: str | None) -> str:
    """What the caller of ``operation`` can do about a refusal."""
    names = NARROWING_PARAMETERS.get(operation or "")
    if names:
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
        return f"Narrow the request with {listed}."
    if operation in (*_WHOLE_ACCOUNT, "get_tax_year_report"):
        return (
            "This account has more bets than one answer can explain. The same request "
            "without provenance still answers."
        )
    return "The same request without provenance still answers."


class ProvenanceIncomplete(ApiError):
    def __init__(self, path: str, reason: str) -> None:
        super().__init__(
            500,
            "provenance_incomplete",
            "The provenance of this answer could not be verified, so none is given.",
        )
        self.path = path
        self.reason = reason


class ProvenanceTooLarge(ApiError):
    def __init__(self, limit: int, operation: str | None = None) -> None:
        super().__init__(
            422,
            "provenance_too_large",
            "This answer needs more provenance than one response may carry. " + hint_for(operation),
            details={"limit_bytes": limit},
        )


class Out(dict[str, Any]):
    """The outputs of one call, and its index in the carrier's calls."""

    index: int = -1


class Calc(Protocol):
    def calc(
        self,
        method_id: str,
        *,
        bind: Mapping[str, str] | None = None,
        links: Mapping[str, tuple[Out, str]] | None = None,
        **kwargs: Any,
    ) -> Out: ...

    def stored(
        self, record: Mapping[str, Any], input_name: str, *, bind: Mapping[str, str] | None = None
    ) -> Out: ...

    def mark(self, path: str, marker: Marker) -> None: ...

    def seal(self, model: M) -> M: ...


class _Plain:
    """The carrier of a request without provenance: runs methods, records nothing."""

    def calc(
        self,
        method_id: str,
        *,
        bind: Mapping[str, str] | None = None,
        links: Mapping[str, tuple[Out, str]] | None = None,
        **kwargs: Any,
    ) -> Out:
        for name, (source, output) in (links or {}).items():
            kwargs[name] = source[output]
        return Out(registry.run(method_id, **kwargs))

    def stored(
        self, record: Mapping[str, Any], input_name: str, *, bind: Mapping[str, str] | None = None
    ) -> Out:
        return Out(record["outputs"])

    def mark(self, path: str, marker: Marker) -> None:
        return None

    def seal(self, model: M) -> M:
        return model


_PLAIN = _Plain()


class NoProvenance:
    enabled = False
    now: datetime | None = None
    operation: str | None = None

    def carrier(self, as_of: datetime | None = None) -> Calc:
        return _PLAIN

    def check_total(self, result: Any) -> None:
        return None


NO_PROVENANCE = NoProvenance()


class Collector:
    """The provenance of one request: its clock and its byte budget."""

    enabled = True

    def __init__(
        self,
        now: datetime,
        limit: int = MAX_PROVENANCE_BYTES,
        operation: str | None = None,
        *,
        tag_key: bytes | None = None,
        tag_max: int | None = None,
        data_mode: str | None = None,
    ) -> None:
        self.now = now
        self.limit = limit
        self.operation = operation
        self.used = 0
        #: The request options this answer was asked with (F06: ``dollar_view``): the
        #: numbers declared for them are bound, and so checked by ``seal``.
        self.options: frozenset[str] = frozenset()
        #: F07: with a key, every sealed provenance of at most ``tag_max`` bytes is tagged
        #: (``provenance.tag``). Without one (every collector but a request's), nothing is.
        self.tag_key = tag_key
        self.tag_max = tag_max
        self.data_mode = data_mode

    def carrier(self, as_of: datetime | None = None) -> Carrier:
        """A carrier for one response object. ``as_of`` is the instant its numbers are as
        of, when that is not the request's clock (F01: a slip priced from the snapshot
        archive at its placement time); every clock its calls record must equal it."""
        return Carrier(self, as_of)

    def charge(self, size: int) -> None:
        self.used += size
        if self.used > self.limit:
            raise ProvenanceTooLarge(self.limit, self.operation)

    def check_total(self, result: Any) -> None:
        """The boundary pass: every embedded member of the final answer, a nested carrier
        counted each time it is embedded, must fit the budget."""
        total = sum(_members(result))
        if total > self.limit:
            raise ProvenanceTooLarge(self.limit, self.operation)


def _size(provenance: ProvenanceOut) -> int:
    if provenance._size is None:
        provenance._size = len(provenance.__pydantic_serializer__.to_json(provenance))
    return provenance._size


def _members(value: Any) -> list[int]:
    found: list[int] = []
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, ProvenanceOut):
            found.append(_size(item))
        elif isinstance(item, BaseModel):
            stack.extend(getattr(item, name) for name in type(item).model_fields)
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
    return found


class Carrier:
    """The calls behind one response object."""

    def __init__(self, collector: Collector, as_of: datetime | None = None) -> None:
        self.collector = collector
        #: The instant the numbers are as of: the request's clock unless given.
        self.as_of = as_of if as_of is not None else collector.now
        self.inputs: dict[str, Any] = {}
        self.calls: list[ProvenanceCallOut] = []
        self.outputs: list[Out] = []
        self.fields: dict[str, ProvenanceFieldOut] = {}

    def _input(self, name: str, value: Any) -> None:
        value = plain(value)
        if name in self.inputs and not same(self.inputs[name], value):
            raise ProvenanceIncomplete(name, "one input name holds two values")
        self.inputs[name] = value

    def _bind(self, index: int, bind: Mapping[str, str] | None) -> None:
        for path, output in (bind or {}).items():
            if path in self.fields:
                raise ProvenanceIncomplete(path, "bound twice")
            self.fields[path] = ProvenanceFieldOut(call=index, output=output)

    def calc(
        self,
        method_id: str,
        *,
        bind: Mapping[str, str] | None = None,
        links: Mapping[str, tuple[Out, str]] | None = None,
        **kwargs: Any,
    ) -> Out:
        method = registry.get(method_id)
        data = {name: value for name, value in kwargs.items() if name in method.inputs}
        args = {name: value for name, value in kwargs.items() if name not in method.inputs}
        for name, value in data.items():
            self._input(name, value)
        linked: dict[str, tuple[int, str]] = {}
        for name, (source, output) in (links or {}).items():
            linked[name] = (source.index, output)
            kwargs[name] = source[output]
        out = Out(registry.run(method.id, method.version, **kwargs))
        out.index = len(self.calls)
        self.calls.append(
            ProvenanceCallOut(
                method=method.id,
                version=method.version,
                inputs=list(data),
                links=linked or None,
                args=args or None,
            )
        )
        self.outputs.append(out)
        self._bind(out.index, bind)
        return out

    def stored(
        self, record: Mapping[str, Any], input_name: str, *, bind: Mapping[str, str] | None = None
    ) -> Out:
        """The call recorded with a stored number, rerun at its recorded version on its
        recorded inputs. The caller has checked that the record describes the row."""
        method = registry.get(record["method"], record["version"])
        if not method.stored or method.inputs != (input_name,):
            raise ProvenanceIncomplete(input_name, "not a stored method")
        self._input(input_name, record["inputs"])
        out = Out(registry.run(method.id, method.version, **{input_name: record["inputs"]}))
        if not same(plain(out), plain(record["outputs"])):
            raise ProvenanceIncomplete(input_name, "the stored call does not reproduce its outputs")
        out.index = len(self.calls)
        self.calls.append(
            ProvenanceCallOut(
                method=method.id,
                version=method.version,
                inputs=[input_name],
                as_of=datetime.fromisoformat(record["computed_at"]),
            )
        )
        self.outputs.append(out)
        self._bind(out.index, bind)
        return out

    def mark(self, path: str, marker: Marker) -> None:
        if path in self.fields:
            raise ProvenanceIncomplete(path, "bound twice")
        self.fields[path] = ProvenanceFieldOut(unrecorded=marker)

    def seal(self, model: M) -> M:
        try:
            provenance = self._verified(model)
        except ProvenanceIncomplete as error:
            logger.error(
                "provenance_incomplete",
                extra={"model": type(model).__name__, "path": error.path, "reason": error.reason},
            )
            raise
        self._tag(provenance, type(model).__name__)
        self.collector.charge(_size(provenance))
        model.provenance = provenance  # type: ignore[attr-defined]
        return model

    def _tag(self, provenance: ProvenanceOut, carrier: str) -> None:
        """F07: mark provenance this API issued, when it is small enough to be posted back.
        The about 80 bytes are charged to the budget with the rest."""
        collector = self.collector
        if collector.tag_key is None or collector.tag_max is None:
            return
        text = provenance.__pydantic_serializer__.to_json(provenance)
        if len(text) > collector.tag_max:
            # Left untagged; its encoding is the size charged, so it is not encoded again.
            provenance._size = len(text)
            return
        provenance.carrier = carrier
        provenance.tag = _tag.sign(
            collector.tag_key, collector.data_mode or "", carrier, json.loads(text)
        )
        provenance._size = None

    def _verified(self, model: BaseModel) -> ProvenanceOut:
        body = json.loads(model.model_dump_json())
        bounds = bound_paths(type(model), self.collector.options)
        expected = {b.path for b in bounds}
        for path in self.fields:
            if path not in expected:
                raise ProvenanceIncomplete(path, "not a bound path of this object")
        used_calls: set[int] = set()
        for bound in bounds:
            field = self.fields.get(bound.path)
            if field is None:
                raise ProvenanceIncomplete(bound.path, "no entry")
            if field.unrecorded is not None:
                if not bound.stored:
                    raise ProvenanceIncomplete(bound.path, "a marker on a field that is not stored")
                continue
            assert field.call is not None and field.output is not None
            call = self.calls[field.call]
            try:
                method = registry.get(call.method, call.version)
            except registry.UnknownMethod as exc:
                raise ProvenanceIncomplete(bound.path, "unregistered method") from exc
            if call.method not in bound.methods:
                raise ProvenanceIncomplete(bound.path, f"{call.method} is not declared for it")
            if field.output not in method.outputs:
                raise ProvenanceIncomplete(bound.path, "no such output")
            if not same(extract(body, bound.path), plain(self.outputs[field.call][field.output])):
                raise ProvenanceIncomplete(bound.path, "the value differs from the call's output")
            used_calls.add(field.call)
        for index, call in enumerate(self.calls):
            for source, _ in (call.links or {}).values():
                if not (
                    source < index
                    and registry.get(self.calls[source].method, self.calls[source].version).stored
                ):
                    raise ProvenanceIncomplete(
                        call.method, "a link must point to an earlier stored call"
                    )
                used_calls.add(source)
        if used_calls != set(range(len(self.calls))):
            raise ProvenanceIncomplete("calls", "a call no field uses")
        named = {name for call in self.calls for name in call.inputs}
        if named != set(self.inputs):
            raise ProvenanceIncomplete("inputs", "an input no call uses")
        clock = self.inputs.get("clock")
        if clock is not None and clock.get("now") != iso(self.as_of):
            raise ProvenanceIncomplete("clock", "as_of differs from the clock of the calls")
        return ProvenanceOut(
            as_of=self.as_of, inputs=self.inputs, calls=self.calls, fields=self.fields
        )


Provenance = NoProvenance | Collector
