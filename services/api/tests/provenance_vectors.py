"""Test vectors and digests of the P0.2 methods: shared by the method tests and by
``scripts/pin_method_vectors.py``.

* ``provenance_data/vectors/<id>@<version>.json``: ``curated`` cases (``provenance_curated``)
  and ``harvested`` cases (up to :data:`HARVEST` distinct calls from the fixture responses,
  the ones with the smallest SHA-256 of their canonical inputs), each ``{"inputs",
  "outputs"}``.
* ``provenance_data/method_digests.json``: per ``id@version``, the SHA-256 of its vector
  file, the SHA-256 of :data:`SEEDED` cases drawn by its sampler from a seed derived from
  its name, and whether it is retired.
"""

from __future__ import annotations

import hashlib
import json
import random
import zlib
from pathlib import Path
from typing import Any

from oddvex_api.provenance import registry

DATA = Path(__file__).parent / "provenance_data"
VECTORS = DATA / "vectors"
DIGESTS = DATA / "method_digests.json"
HARVEST = 40
SEEDED = 300
MAX_VECTOR_BYTES = 2_000_000


def canonical(value: Any) -> str:
    """Canonical JSON: sorted keys, no spaces, floats by ``repr``."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def vector_path(ref: str) -> Path:
    return VECTORS / f"{ref}.json"


def seeded_cases(method: registry.Method) -> list[list[Any]]:
    """``SEEDED`` ``[inputs, outputs]`` pairs from the method's sampler, seeded by its name."""
    rng = random.Random(zlib.crc32(method.ref.encode()))
    cases = []
    for _ in range(SEEDED):
        kwargs = method.sample(rng)
        out = registry.run(method.id, method.version, **kwargs)
        cases.append(json.loads(canonical([kwargs, out])))
    return cases


def seeded_digest(method: registry.Method) -> str:
    return sha256(canonical(seeded_cases(method)))


def render(ref: str, curated: list[dict[str, Any]], harvested: list[dict[str, Any]]) -> str:
    """A vector file, one case per line."""
    method_id, version = ref.rsplit("@", 1)

    def block(cases: list[dict[str, Any]]) -> str:
        return "[\n" + ",\n".join(canonical(case) for case in cases) + "\n]" if cases else "[]"

    return (
        f'{{"method":{canonical(method_id)},"version":{int(version)},\n'
        f'"curated":{block(curated)},\n"harvested":{block(harvested)}}}\n'
    )


def load_digests() -> dict[str, dict[str, Any]]:
    return json.loads(DIGESTS.read_text()) if DIGESTS.exists() else {}  # type: ignore[no-any-return]
