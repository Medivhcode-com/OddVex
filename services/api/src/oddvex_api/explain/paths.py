"""Paths of single figures (F07).

A path is a P0.2 field path with each list level written as an index, and at most one
``*``, which must be the last list level: ``holds[1].hold``, ``books[2].outcomes[0].price``,
``totals.roi`` or ``series[3].points[*].price`` (one plotted series of a chart).
:func:`pattern` turns it into the key of ``provenance.fields``; :func:`select` reads the
element at its indices from the value of the whole pattern. Standard library only.
"""

from __future__ import annotations

import re
from typing import Any

MAX_PATH_LENGTH = 300

_NAME = r"[a-z_][a-z0-9_]*"
_LEVEL = r"\[(?:\d{1,5}|\*)\]"
_GRAMMAR = re.compile(rf"^{_NAME}(?:{_LEVEL})*(?:\.{_NAME}(?:{_LEVEL})*)*$")
_INDEX = re.compile(r"\[(\d{1,5}|\*)\]")


class UnknownPath(ValueError):
    """The path is not well formed, or names no element of the value."""


def check(path: str) -> None:
    """Raise :class:`UnknownPath` unless ``path`` follows the grammar: at most 300
    characters, and a ``*`` only as the last list level."""
    if len(path) > MAX_PATH_LENGTH or not _GRAMMAR.match(path):
        raise UnknownPath("This is not the path of a figure.")
    levels = indices(path)
    if None in levels[:-1]:
        raise UnknownPath("Only the last list level of a path may be *.")


def pattern(path: str) -> str:
    """The path with every index replaced by ``*``: its key in ``provenance.fields``."""
    return _INDEX.sub("[*]", path)


def indices(path: str) -> list[int | None]:
    """Each list level's index, or ``None`` for ``*``."""
    return [None if found == "*" else int(found) for found in _INDEX.findall(path)]


def select(value: Any, levels: list[int | None]) -> Any:
    """The element of ``value`` (the whole pattern's value, one list per level) at
    ``levels``; ``None`` keeps a whole level. ``None`` under a null parent."""
    node = value
    for level in levels:
        if node is None:
            return None
        if not isinstance(node, list):
            raise UnknownPath("This path names no figure on this screen.")
        if level is None:
            return node
        if level >= len(node):
            raise UnknownPath("This path names no figure on this screen.")
        node = node[level]
    return node


def is_prefix(parent: str, child: str) -> bool:
    """Whether the dotted pattern ``parent`` is a token prefix of ``child`` (the empty
    parent is a prefix of every pattern)."""
    if not parent:
        return True
    return child == parent or child.startswith(parent + ".")


def list_depth(path: str) -> int:
    return path.count("[*]")
