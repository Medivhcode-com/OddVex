"""The boundary check of a Dollar View answer (F06).

Every Dollar View member declares the price it restates (``x-oddvex-restates``, set by
``schemas.dollars_field``). :func:`verify` walks an answer and refuses it when a price is
there and its restatement is not: 500 ``dollar_view_incomplete`` (logged with the path),
never an answer with some prices restated and others not. The schema tests walk the same
declarations, so a new price without one fails there first.
"""

from __future__ import annotations

import functools
import logging
from typing import Any

from pydantic import BaseModel

from ..errors import ApiError
from .view import DollarView

logger = logging.getLogger("oddvex.dollar_view")


class DollarViewIncomplete(ApiError):
    def __init__(self, path: str) -> None:
        super().__init__(
            500,
            "dollar_view_incomplete",
            "The dollar amounts of this answer could not be completed, so none are given.",
        )
        self.path = path


@functools.cache
def siblings(model: type[BaseModel]) -> tuple[tuple[str, str], ...]:
    """``(member, restated field)`` of every Dollar View member a model declares."""
    found = []
    for name, info in model.model_fields.items():
        extra = info.json_schema_extra
        restates = extra.get("x-oddvex-restates") if isinstance(extra, dict) else None
        if isinstance(restates, str):
            found.append((name, restates))
    return tuple(found)


def missing(value: Any, where: str = "") -> str | None:
    """The path of the first price without its restatement, or ``None``."""
    if isinstance(value, BaseModel):
        for member, restated in siblings(type(value)):
            if getattr(value, restated) is not None and getattr(value, member) is None:
                return f"{where}.{member}" if where else member
        for name in type(value).model_fields:
            if name == "provenance":
                continue
            found = missing(getattr(value, name), f"{where}.{name}" if where else name)
            if found is not None:
                return found
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found = missing(item, f"{where}[{index}]")
            if found is not None:
                return found
    return None


def verify(model: Any) -> None:
    """Refuse an answer in which a price lacks its restatement."""
    path = missing(model)
    if path is not None:
        logger.error("dollar_view_incomplete", extra={"path": path})
        raise DollarViewIncomplete(path)


def verified[T](dollars: DollarView, result: T) -> T:
    """``result`` after the boundary check, when the answer restates its prices."""
    if dollars.on:
        verify(result)
    return result
