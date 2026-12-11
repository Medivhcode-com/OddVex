"""The tag on provenance the API issued (P0.2, added by F07).

``POST /v1/explain`` explains only provenance this API sealed: when a request asked for
``provenance=true``, :meth:`collector.Carrier.seal` adds the carrier's model name and an
HMAC-SHA256 over the data mode, that name and a canonical JSON of the provenance. A caller
cannot make an explanation present quotes, times or books OddVex did not issue, or claim
another carrier's labels, and a malformed record never reaches a re-run.

Standard library only. The key is derived from the existing ``jwt_secret``, so rotating
that secret also invalidates every tag in the clients' hands (they reload).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
from typing import Any

_CONTEXT = b"oddvex/explain-tag/v1"

#: Room left in an explain request for everything but the provenance: the ``path`` (at
#: most 300 characters), ``shown`` (one plotted chart series is the largest, about 4 KB on
#: synthetic data) and the wrapper. A provenance larger than the body limit minus this is
#: not tagged, because a request carrying it could not be posted.
BODY_MARGIN = 8 * 1024


def largest_taggable(max_explain_body_bytes: int) -> int:
    """The largest provenance, in encoded bytes, that is tagged."""
    return max_explain_body_bytes - BODY_MARGIN


def key_from(jwt_secret: str) -> bytes:
    """The tag key: HMAC-SHA256 of a fixed context under the JWT secret."""
    return hmac.new(jwt_secret.encode(), _CONTEXT, hashlib.sha256).digest()


def _integral(value: Any) -> Any:
    """``value`` with every integral float written as an integer, so the JSON a JavaScript
    or Hermes client writes back (``50`` for ``50.0``, ``0`` for ``-0.0``) is the same."""
    # Rebuilt without recursion: a provenance object can nest deeply (charts, facts).
    out = _copy(value)
    stack: list[Any] = [out]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, item in node.items():
                node[key] = _copy(item)
                stack.append(node[key])
        elif isinstance(node, list):
            for index, item in enumerate(node):
                node[index] = _copy(item)
                stack.append(node[index])
    return out


def _copy(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a provenance number is not finite")
        return int(value) if value.is_integer() else value
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, list):
        return list(value)
    return value


def canonical(document: dict[str, Any]) -> bytes:
    """The canonical text of a provenance object's JSON form, without ``carrier`` and
    ``tag``: sorted keys, no spaces, ASCII only, integral floats as integers."""
    plain = {key: value for key, value in document.items() if key not in ("carrier", "tag")}
    return json.dumps(
        _integral(plain),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode()


def sign(key: bytes, data_mode: str, carrier: str, document: dict[str, Any]) -> str:
    """The tag: base64url without padding of HMAC-SHA256 over the data mode, the carrier
    model's name and :func:`canonical`."""
    message = data_mode.encode() + b"\n" + carrier.encode() + b"\n" + canonical(document)
    digest = hmac.new(key, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def verify(key: bytes, data_mode: str, carrier: str, document: dict[str, Any], tag: str) -> bool:
    try:
        expected = sign(key, data_mode, carrier, document)
    except (ValueError, RecursionError):
        return False
    return hmac.compare_digest(expected.encode(), tag.encode())
