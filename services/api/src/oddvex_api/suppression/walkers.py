"""Walkers that find code which could show or send something without the hook.

They back the P0.6 tests that make a new channel or surface fail closed:

* :func:`unhooked_senders` and :func:`channel_classes` walk the imported classes: every
  class with a ``deliver`` or ``send`` method must subclass a hooked base;
* :func:`hook_bypasses` walks the source (AST): rows go into ``notifications`` and
  ``email_outbox`` only from the hooked bases, whatever the method is called;
* :func:`price_bearing_operations` walks an OpenAPI document: every operation whose
  2xx answer can hold a price (a ``PriceOut``) or a field named like market content;
* :func:`surface_routes_without_viewer` walks the application's routes: every
  registered surface must depend on the viewer dependency, where the hook runs.

Nothing here runs while the API serves requests.
"""

from __future__ import annotations

import ast
import inspect
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from types import ModuleType
from typing import Any

from .registry import NOT_A_CHANNEL

#: Schemas that carry a price. An operation whose answer can reach one shows prices.
PRICE_SCHEMAS = frozenset({"PriceOut", "BestPriceOut"})

#: Property names that hold market content (a price, odds, a line, an edge, a hold, a
#: consensus, an implied or fair probability), whatever schema they sit in: a future
#: answer that shows such a field without ``PriceOut`` is found too.
MARKET_FIELD = re.compile(
    r"^(?:price|odds|american|decimal|line|moneyline|ev|hold|vig)$"
    r"|^(?:edge|consensus|implied|fair|no_vig)(?:_\w+)?$"
    r"|^\w+_(?:price|prices|odds|line|lines|moneyline|ev|edge|hold|vig)$"
)

#: Which file may write which table, and which file may call which delivery method.
_WRITERS = {
    "Notification": "notifications/channels.py",
    "EmailOutbox": "mailer/sender.py",
}
_DELIVERY = {"_deliver": "notifications/channels.py", "_send": "mailer/sender.py"}
_TABLES = {"notifications": "Notification", "email_outbox": "EmailOutbox"}
_RAW_INSERT = re.compile(r"\binsert\s+into\s+\"?(notifications|email_outbox)\b", re.IGNORECASE)


# ---------------------------------------------------------------------- classes
def _bases() -> tuple[type, type]:
    from ..mailer.sender import EmailSender
    from ..notifications.channels import NotificationChannel

    return NotificationChannel, EmailSender


def _own_classes(module: ModuleType) -> Iterable[type]:
    for _, value in inspect.getmembers(module, inspect.isclass):
        if value.__module__ == module.__name__:
            yield value


def unhooked_senders(modules: Iterable[ModuleType]) -> list[str]:
    """``module.Class`` of every class defined in ``modules`` that has a ``deliver`` or a
    ``send`` method but does not subclass a hooked base and is not in ``NOT_A_CHANNEL``."""
    hooked = _bases()
    found: list[str] = []
    for module in modules:
        for cls in _own_classes(module):
            name = f"{cls.__module__}.{cls.__qualname__}"
            if cls in hooked or issubclass(cls, hooked) or name in NOT_A_CHANNEL:
                continue
            if any(callable(getattr(cls, method, None)) for method in ("deliver", "send")):
                found.append(name)
    return sorted(found)


def channel_classes(modules: Iterable[ModuleType]) -> tuple[list[type], list[type]]:
    """The concrete notification channels and email senders defined in ``modules``."""
    channel_base, sender_base = _bases()
    channels: list[type] = []
    senders: list[type] = []
    for module in modules:
        for cls in _own_classes(module):
            if inspect.isabstract(cls):
                continue
            if issubclass(cls, channel_base):
                channels.append(cls)
            elif issubclass(cls, sender_base):
                senders.append(cls)
    return channels, senders


# -------------------------------------------------------------------------- AST
def _names_in(node: ast.AST) -> set[str]:
    """Every name in ``node``, bare (``Notification``) or reached through an attribute
    (``models.Notification``)."""
    names: set[str] = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Name):
            names.add(item.id)
        elif isinstance(item, ast.Attribute):
            names.add(item.attr)
    return names


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def hook_bypasses(package_root: Path) -> list[str]:
    """``path:line message`` for every place in the package that writes a notification or
    an email row, or calls a delivery method, outside the hooked base for it.

    A write is a model constructor call (``Notification(...)``, also through a module
    or any other attribute: ``models.Notification(...)``), an ``insert(...)`` of the model
    or its table, a reference to its ``__table__``, or a raw ``INSERT INTO`` text.
    """
    found: list[tuple[str, int, str]] = []
    for path in sorted(package_root.rglob("*.py")):
        relative = path.relative_to(package_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            written: set[str] = set()
            if isinstance(node, ast.Call):
                name = _call_name(node)
                if name in _WRITERS:  # Notification(...) or models.Notification(...)
                    written.add(name)
                elif name == "insert" and node.args:
                    written |= _names_in(node.args[0]) & set(_WRITERS)
                elif name in _DELIVERY and relative != _DELIVERY[name]:
                    found.append((relative, line, f"calls {name} outside the hooked base"))
            elif isinstance(node, ast.Attribute) and node.attr == "__table__":
                owner = node.value
                owner_name = (
                    owner.id
                    if isinstance(owner, ast.Name)
                    else owner.attr
                    if isinstance(owner, ast.Attribute)
                    else ""
                )
                if owner_name in _WRITERS:
                    written.add(owner_name)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                match = _RAW_INSERT.search(node.value)
                if match:
                    written.add(_TABLES[match.group(1).lower()])
            for model in sorted(written):
                if relative != _WRITERS[model]:
                    found.append((relative, line, f"writes {model} outside {_WRITERS[model]}"))
    found.sort(key=lambda item: (item[0], item[1]))
    return [f"{path}:{line} {message}" for path, line, message in found]


# ---------------------------------------------------------------------- OpenAPI
def _reaches_price(node: Any, schemas: dict[str, Any], seen: frozenset[str]) -> bool:
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict) and any(MARKET_FIELD.match(str(k)) for k in properties):
            return True
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[-1]
            if name in PRICE_SCHEMAS:
                return True
            if name in seen or name not in schemas:
                return False
            return _reaches_price(schemas[name], schemas, seen | {name})
        return any(_reaches_price(value, schemas, seen) for value in node.values())
    if isinstance(node, list):
        return any(_reaches_price(value, schemas, seen) for value in node)
    return False


def price_bearing_operations(document: dict[str, Any]) -> set[str]:
    """Operation ids whose 2xx answer can hold a price or a market field (follows every
    ``$ref``)."""
    schemas = document.get("components", {}).get("schemas", {})
    found: set[str] = set()
    for path_item in document.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            for status, response in operation.get("responses", {}).items():
                if str(status).startswith("2") and _reaches_price(response, schemas, frozenset()):
                    found.add(str(operation["operationId"]))
    return found


# ----------------------------------------------------------------------- routes
def _depends_on(dependant: Any, target: Callable[..., Any]) -> bool:
    pending = [dependant]
    while pending:
        current = pending.pop()
        if current.call is target:
            return True
        pending.extend(current.dependencies)
    return False


def _flat(routes: Iterable[Any]) -> Iterable[Any]:
    """Every route, including those of included routers. This FastAPI includes routers
    lazily (``app.routes`` holds the router, not its routes); ``iter_route_contexts``
    yields each route with the dependencies it is served with."""
    from fastapi import routing

    flatten = getattr(routing, "iter_route_contexts", None)
    return flatten(list(routes)) if flatten is not None else routes


def surface_routes_without_viewer(
    routes: Iterable[Any], surfaces: Iterable[str], viewer: Callable[..., Any]
) -> list[str]:
    """Registered surfaces whose route does not depend on ``viewer``, and registered
    surfaces with no route at all."""
    wanted = set(surfaces)
    seen: set[str] = set()
    missing: list[str] = []
    for route in _flat(routes):
        operation_id = getattr(route, "operation_id", None)
        if operation_id not in wanted:
            continue
        seen.add(operation_id)
        if not _depends_on(route.dependant, viewer):
            missing.append(operation_id)
    missing.extend(sorted(wanted - seen))
    return sorted(missing)
