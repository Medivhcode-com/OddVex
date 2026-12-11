"""Build one explanation from the provenance of the object that holds the figure (F07).

The single enforcing mechanism of Tap to Explain: :func:`build` finds the call that
produced the figure's path, keeps that call and the earlier calls it links to (the
closure), obtains the closure's value (re-run through P0.2's replay, or read from the body
the server has just sealed) and refuses with 409 ``explanation_mismatch`` unless that value
equals the value the screen shows, exactly. So an explanation exists only when its own
inputs reproduce the displayed figure, at request time and not only in tests.

It computes no number of its own: the figure is the re-run (or sealed) output, which equals
``shown``; every other number in the answer is a recorded input written verbatim.

No database, provider, cache, application object or ``oddvex_api.errors`` (a test checks
the imports): failures are :class:`ExplainError` subclasses that the router maps.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from ..provenance import registry
from ..provenance.bindings import _unwrap as unwrap_annotation
from ..provenance.bindings import bound_paths
from ..provenance.replay import calls_with_arguments, extract, plain, same
from ..provenance.schemas import ProvenanceCallOut, ProvenanceFieldOut, ProvenanceOut
from . import paths, presenters, texts
from .schemas import BookOut, ExplanationOut, InputOut, RowOut, StepOut, SubjectOut

logger = logging.getLogger("oddvex.explain")

#: The members of a ``PriceOut``: a display of one of them explains the whole price.
_PRICE_MEMBERS = ("american", "decimal", "fractional", "implied_probability")


@functools.cache
def _price_paths(carrier: type[BaseModel]) -> frozenset[str]:
    """The patterns of a carrier whose value is a price object (every member of
    :data:`_PRICE_MEMBERS`), found from the model without importing it."""
    found: set[str] = set()
    stack: list[tuple[type[BaseModel], str]] = [(carrier, "")]
    while stack:
        model, prefix = stack.pop()
        for name, info in model.model_fields.items():
            if name == "provenance":
                continue
            inner, levels = unwrap_annotation(info.annotation)
            path = prefix + name + "[*]" * levels
            if not (isinstance(inner, type) and issubclass(inner, BaseModel)):
                continue
            if set(_PRICE_MEMBERS) <= set(inner.model_fields):
                found.add(path)
            elif "provenance" not in inner.model_fields:
                stack.append((inner, path + "."))
    return frozenset(found)


class ExplainError(Exception):
    status = 422
    code = "invalid_provenance"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnknownPathError(ExplainError):
    code = "unknown_path"


class InvalidProvenance(ExplainError):
    code = "invalid_provenance"

    def __init__(self, message: str = "This figure's record is not complete.") -> None:
        super().__init__(message)


class UnknownMethodError(ExplainError):
    code = "unknown_method"


class Mismatch(ExplainError):
    status = 409
    code = "explanation_mismatch"

    def __init__(self) -> None:
        super().__init__(
            "This figure does not match its record. Refresh the screen to see the current figure."
        )


class MissingText(ExplainError):
    status = 500
    code = "explanation_missing"


# ------------------------------------------------------------------ closures
def closure(provenance: ProvenanceOut, start: int) -> list[int]:
    """``start`` and every earlier call it links to, transitively, ascending. A link must
    name an existing call with a lower index (a self link, a forward link or a cycle is
    refused, never followed)."""
    calls = provenance.calls
    if not 0 <= start < len(calls):
        raise InvalidProvenance()
    seen: set[int] = set()
    pending = [start]
    while pending:
        index = pending.pop()
        if index in seen:
            continue
        seen.add(index)
        for source, _ in (calls[index].links or {}).values():
            if not (isinstance(source, int) and 0 <= source < index):
                raise InvalidProvenance()
            pending.append(source)
    return sorted(seen)


def _call_dict(call: ProvenanceCallOut, renumber: Mapping[int, int]) -> dict[str, Any]:
    out: dict[str, Any] = {"method": call.method, "version": call.version, "inputs": call.inputs}
    if call.links:
        out["links"] = {name: [renumber[src], output] for name, (src, output) in call.links.items()}
    if call.args:
        out["args"] = call.args
    if call.as_of is not None:
        out["as_of"] = call.as_of
    return out


def _record_parts(
    provenance: ProvenanceOut, indexes: list[int]
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[int, int]]:
    """The closure's inputs (by reference) and calls re-indexed ``0..k``."""
    renumber = {old: new for new, old in enumerate(indexes)}
    inputs: dict[str, Any] = {}
    for old in indexes:
        for name in provenance.calls[old].inputs:
            if name not in provenance.inputs:
                raise InvalidProvenance()
            inputs[name] = provenance.inputs[name]
    calls = [_call_dict(provenance.calls[old], renumber) for old in indexes]
    return inputs, calls, renumber


def _outputs(
    provenance: ProvenanceOut, indexes: list[int], memo: dict[Any, Any]
) -> list[dict[str, Any]]:
    """Each closure call's outputs, re-run from the record. ``memo`` holds re-runs of
    this one provenance object (keyed by closure)."""
    key = tuple(indexes)
    if key not in memo:
        inputs, calls, _ = _record_parts(provenance, indexes)
        try:
            done = calls_with_arguments({"inputs": inputs, "calls": calls})
        except registry.UnknownMethod as exc:
            raise UnknownMethodError(
                "This figure was worked out by a method this server does not know."
            ) from exc
        except Exception as exc:  # malformed inputs of a record: never a 500
            logger.info("explain_rerun_failed", extra={"method": calls[-1]["method"]})
            raise InvalidProvenance() from exc
        memo[key] = [outputs for _, _, _, outputs in done]
    return memo[key]  # type: ignore[no-any-return]


# --------------------------------------------------------------------- texts
def _text(method: str, version: int, output: str) -> texts.Text:
    found = texts.OUTPUTS.get((method, version), {}).get(output)
    if found is None:
        raise MissingText("No explanation is written for this figure yet.")
    return found


def value_text(value: Any) -> str:
    """The figure written verbatim: a price or other object as its members, a list as
    its length."""
    if isinstance(value, list):
        return f"{len(value)} values"
    if isinstance(value, dict):
        return ", ".join(
            f"{key.replace('_', ' ')} {presenters.text(item)}" for key, item in value.items()
        )
    return presenters.text(value)


def _arguments(call: ProvenanceCallOut) -> list[RowOut]:
    return [
        RowOut(label=presenters.ARG_LABELS.get(name, name), value=presenters.text(value))
        for name, value in (call.args or {}).items()
    ]


# --------------------------------------------------------------------- build
def build(
    provenance: ProvenanceOut,
    carrier: type[BaseModel],
    path: str,
    shown: Any,
    *,
    book_names: Mapping[str, str],
    data_mode: str,
    body: Mapping[str, Any] | None = None,
    include_record: bool = False,
    memo: dict[Any, Any] | None = None,
) -> ExplanationOut:
    """The explanation of the figure at ``path`` of a ``carrier`` object.

    ``body`` is the JSON form (without ``provenance``) of the object the server has just
    sealed (``POST /v1/bets/explain``): the figure is read from it and nothing is re-run,
    because ``seal()`` proved every bound value equals its call's output. Without it the
    closure is re-run from ``provenance`` (``POST /v1/explain``, whose router has checked
    the tag first). ``memo`` may hold re-runs of this same provenance object."""
    memo = {} if memo is None else memo
    try:
        paths.check(path)
    except paths.UnknownPath as exc:
        raise UnknownPathError(str(exc)) from exc
    pattern = paths.pattern(path)
    levels = paths.indices(path)
    bounds = bound_paths(carrier)
    numbers = {bound.path for bound in bounds if bound.role == "number"}
    if pattern not in numbers:
        head, _, last = pattern.rpartition(".")
        if head in numbers and head in _price_paths(carrier) and last in _PRICE_MEMBERS:
            raise UnknownPathError("Explain the whole price this figure belongs to.")
        raise UnknownPathError("This path names no figure that can be explained.")
    field = provenance.fields.get(pattern)
    if field is None:
        raise InvalidProvenance()
    if field.unrecorded is not None:
        return _marker(path, field, provenance, data_mode)
    if field.call is None or field.output is None:
        raise InvalidProvenance()
    indexes = closure(provenance, field.call)
    position = indexes.index(field.call)
    call = provenance.calls[field.call]
    try:
        if body is not None:
            element = paths.select(extract(body, pattern), levels)
        else:
            outputs = _outputs(provenance, indexes, memo)
            if field.output not in outputs[position]:
                raise InvalidProvenance()
            element = paths.select(outputs[position][field.output], levels)
    except paths.UnknownPath as exc:
        raise UnknownPathError(str(exc)) from exc
    if not same(plain(element), plain(shown)):
        raise Mismatch()

    text = _text(call.method, call.version, field.output)
    inputs, calls, renumber = _record_parts(provenance, indexes)
    steps = _steps(provenance, indexes)
    rows: list[InputOut] = []
    books: list[str] = []
    for name, value in inputs.items():
        label, found, more = presenters.rows_of(name, value, book_names)
        rows.append(
            InputOut(
                name=name,
                label=label,
                rows=[RowOut(label=a, value=b) for a, b in found],
                more=more,
            )
        )
        for key in presenters.books_of(name, value):
            if key not in books:
                books.append(key)
    record = None
    if include_record:
        record = ProvenanceOut(
            as_of=provenance.as_of,
            inputs=inputs,
            calls=[ProvenanceCallOut.model_validate(c) for c in calls],
            fields={pattern: ProvenanceFieldOut(call=renumber[field.call], output=field.output)},
        )
    return ExplanationOut(
        path=path,
        method=call.method,
        version=call.version,
        output=field.output,
        name=text.name,
        summary=list(text.summary),
        formula=text.formula,
        unrecorded=None,
        value=element,
        value_text=value_text(element),
        subjects=_subjects(provenance, bounds, pattern, levels, body, memo),
        as_of=provenance.as_of,
        stored_at=call.as_of,
        steps=steps,
        arguments=_arguments(call),
        inputs=rows,
        source_books=[BookOut(key=key, name=book_names.get(key)) for key in books],
        record=record,
        data_mode=data_mode,
    )


def _steps(provenance: ProvenanceOut, indexes: list[int]) -> list[StepOut]:
    """The earlier calls of the closure, each with the outputs later calls took from it."""
    used: dict[int, list[str]] = {}
    for index in indexes:
        for source, output in (provenance.calls[index].links or {}).values():
            if output not in used.setdefault(source, []):
                used[source].append(output)
    steps = []
    for source in sorted(used):
        call = provenance.calls[source]
        for output in used[source]:
            text = _text(call.method, call.version, output)
            steps.append(
                StepOut(
                    method=call.method,
                    version=call.version,
                    output=output,
                    name=text.name,
                    summary=list(text.summary),
                    formula=text.formula,
                    stored_at=call.as_of,
                    arguments=_arguments(call),
                )
            )
    return steps


def _subjects(
    provenance: ProvenanceOut,
    bounds: tuple[Any, ...],
    pattern: str,
    levels: list[int | None],
    body: Mapping[str, Any] | None,
    memo: dict[Any, Any],
) -> list[SubjectOut]:
    """The labels P0.2 declares for the figure: every subject whose declaring model is a
    prefix of the figure's pattern, read at the figure's indices."""
    found = []
    for bound in bounds:
        if bound.role != "subject" or not paths.is_prefix(bound.owner, pattern):
            continue
        field = provenance.fields.get(bound.path)
        if field is None or field.unrecorded is not None:
            continue
        depth = min(paths.list_depth(bound.path), len(levels))
        try:
            if body is not None:
                whole = extract(body, bound.path)
            else:
                if field.call is None or field.output is None:
                    continue
                indexes = closure(provenance, field.call)
                outputs = _outputs(provenance, indexes, memo)
                whole = outputs[indexes.index(field.call)].get(field.output)
            value = paths.select(whole, levels[:depth])
        except paths.UnknownPath:
            continue
        if isinstance(value, (list, dict)):
            value = value_text(value)
        found.append(SubjectOut(path=bound.path, value=value))
    return found


def _marker(
    path: str, field: ProvenanceFieldOut, provenance: ProvenanceOut, data_mode: str
) -> ExplanationOut:
    """A stored figure written before its record existed: nothing is claimed about how it
    was computed."""
    assert field.unrecorded is not None
    text = texts.MARKERS[field.unrecorded]
    return ExplanationOut(
        path=path,
        method=None,
        version=None,
        output=None,
        name=text.name,
        summary=list(text.summary),
        formula=None,
        unrecorded=field.unrecorded,
        value=None,
        value_text=None,
        subjects=[],
        as_of=provenance.as_of,
        stored_at=None,
        steps=[],
        arguments=[],
        inputs=[],
        source_books=[],
        record=None,
        data_mode=data_mode,
    )
