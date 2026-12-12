"""Tag names and rule texts (F15): the one place a name is cleaned and folded."""

from __future__ import annotations

import unicodedata

from ..errors import ApiError
from ..textnorm import fold
from . import copy
from .limits import FOLDED_LENGTH, NAME_LENGTH


def bad_character(text: str) -> bool:
    """True when ``text`` holds a character that cannot be stored and shown as it is: a
    control, format, surrogate, private-use or unassigned character, or a line or
    paragraph separator (the rule of ``providers/normalize._short_text``)."""
    for character in text:
        category = unicodedata.category(character)
        if category[0] == "C" or category in ("Zl", "Zp"):
            return True
    return False


def _invalid_name(reason: str) -> ApiError:
    return ApiError(422, "invalid_tag_name", copy.NAME_PROBLEMS[reason], details={"reason": reason})


def clean_name(text: str) -> tuple[str, str]:
    """``(name, name_key)``: the name as typed without surrounding blanks, and its folded
    key. 422 ``invalid_tag_name`` with ``details.reason`` (``empty``, ``too_long``,
    ``control_character``, ``folded_too_long``)."""
    name = text.strip()
    if not name:
        raise _invalid_name("empty")
    if len(name) > NAME_LENGTH:
        raise _invalid_name("too_long")
    if bad_character(name):
        raise _invalid_name("control_character")
    key = fold(name)
    if not key:
        raise _invalid_name("empty")
    if len(key) > FOLDED_LENGTH:
        raise _invalid_name("folded_too_long")
    return name, key


def rule_text(value: str, field: str, length: int) -> str:
    """A text condition of a rule, as typed: 1 to ``length`` characters, the same character
    rule as names, and a folded form of at most :data:`FOLDED_LENGTH` characters. 422
    ``invalid_rule`` otherwise."""
    if not value or len(value) > length or bad_character(value) or not fold(value):
        raise invalid_rule(copy.rule_text_problem(field, length))
    if len(fold(value)) > FOLDED_LENGTH:
        raise invalid_rule(copy.rule_text_problem(field, length))
    return value


def invalid_rule(message: str) -> ApiError:
    return ApiError(422, "invalid_rule", message)
