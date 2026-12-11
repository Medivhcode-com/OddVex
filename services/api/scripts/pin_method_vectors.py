#!/usr/bin/env python
"""Pin the provenance test data of P0.2.

``--vectors [--method ID]`` writes ``tests/provenance_data/vectors/<id>@<version>.json`` for
the current version of every method (or of one) that has no file yet: its curated cases
(each checked against the outputs worked out by hand in ``tests/provenance_curated.py``)
and up to 40 calls harvested from the fixture responses. It never overwrites a file: a
changed calculation is a new version. ``--digests`` then records each new file's SHA-256 and
its seeded digest in ``tests/provenance_data/method_digests.json`` and marks every older
version of a method with a new version as retired; it never changes an existing digest.

Since F06 the harvest also reads the Dollar View cases (``DOLLAR_CASES``, with
``dollar_view=true``), so the ``dollars.*`` methods get harvested calls too; files that
exist are never rewritten, so this changes no earlier vector.

``--baseline`` writes ``tests/provenance_data/baseline/<case>.json``: the body of every
``BASELINE_CASES`` request without the ``provenance`` parameter, on SQLite, as the code
answers today. The baseline test compares every later answer with these files, so they are
the proof that moving the arithmetic into named methods changed no number. A later item
that changes an in-scope default body on purpose regenerates them here, in its own pull
request, where the diff shows what moved.

``--builder`` (F12) runs the open scorecard golden fixture (``tests/scorecard_support.py``)
on a fresh SQLite database and writes ``tests/scorecard_data/<key>.json`` (the readable
output) and its SHA-256 under the key ``value_flags:s<signal>:c<scoring>:r<rules>`` in
``tests/scorecard_data/builder_digests.json``. It refuses when the current key is already
pinned: a change to what the builder records is a new rules (or method) version.

``--statements`` writes ``tests/provenance_data/baseline_statements.json``: the SQL text each
default read of ``BASELINE_CASES`` runs, on SQLite. P0.2 recorded it from commit 47a07a2 (the
script run with that commit's ``src`` first on ``PYTHONPATH``). The test that reads it
compares today's statements with the code before the change, so recording it from today's
code would make that comparison pass trivially: the script refuses when ``oddvex_api`` is
imported from this checkout's ``src``.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.provenance_support import (  # noqa: E402
    BASELINE_CASES,
    BASELINE_DIR,
    DOLLAR_CASES,
    DOLLARS,
    ITEM_CASES,
    STATEMENTS_PATH,
    baseline_path,
    build_item_accounts,
    build_tracker_accounts,
    canonical,
    carriers_of,
    case_clients,
    default_statements,
    flagged_clients,
    run_cases,
    set_flag_on,
)

from oddvex_api.config import Settings  # noqa: E402
from oddvex_api.main import create_app  # noqa: E402


def _app_factory(tmp: str) -> Any:
    counter = iter(range(1000))

    def make_app(**overrides: Any) -> Any:
        provider = overrides.pop("provider")
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None,
            env="test",
            database_url=f"sqlite:///{tmp}/pin-{next(counter)}.db",
            rate_limit_enabled=False,
            log_level="WARNING",
            **overrides,
        )
        return create_app(settings, provider=provider)

    return make_app


def write_baseline() -> int:
    with tempfile.TemporaryDirectory() as tmp, case_clients(_app_factory(tmp)) as clients:
        results = run_cases(clients, BASELINE_CASES)
    BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    for case in BASELINE_CASES:
        status, content = results[case.name]
        if status != 200 and status != 201:
            print(f"{case.name}: status {status}", file=sys.stderr)
            return 1
        data = canonical(case, content)
        baseline_path(case).write_bytes(data)
        total += len(data)
    print(f"wrote {len(BASELINE_CASES)} baseline bodies, {total} bytes, to {BASELINE_DIR}")
    return 0


def statements_source_refusal() -> str | None:
    """Why ``--statements`` must not run with the code it would be compared with, or
    ``None`` when ``oddvex_api`` comes from another tree (the commit before the change)."""
    import oddvex_api

    imported = Path(oddvex_api.__file__).resolve()
    if imported.is_relative_to((ROOT / "src").resolve()):
        return (
            f"--statements records the reads of the code before a change, but oddvex_api is "
            f"imported from this checkout ({imported}). Run it with the earlier commit's src "
            f"first on PYTHONPATH."
        )
    return None


def write_statements() -> int:
    import json

    refusal = statements_source_refusal()
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as tmp, case_clients(_app_factory(tmp)) as clients:
        seen = default_statements(clients, build_tracker_accounts(clients("frozen")))
    if any(status != 200 for status, _ in seen.values()):
        print("a default read did not answer 200", file=sys.stderr)
        return 1
    statements = {name: found for name, (_, found) in seen.items()}
    STATEMENTS_PATH.write_text(json.dumps(statements, indent=1) + "\n")
    print(f"wrote the statements of {len(statements)} reads to {STATEMENTS_PATH}")
    return 0


def harvest() -> dict[str, list[dict[str, Any]]]:
    """Every distinct call of the fixture responses with ``provenance=true``, by method: the
    baseline cases and the backlog items' cases."""
    import json

    from tests.provenance_vectors import canonical as canon

    from oddvex_api.provenance.replay import calls_with_arguments

    found: dict[str, dict[str, dict[str, Any]]] = {}
    with tempfile.TemporaryDirectory() as tmp, flagged_clients(_app_factory(tmp)) as clients:
        # The feature items' own cases too (F01 on): their methods are called by no
        # baseline case, so they would have no harvested call otherwise. F03's cases sign
        # in as an account of their own (build_item_accounts).
        cases = [*BASELINE_CASES, *ITEM_CASES]
        accounts = build_tracker_accounts(clients("frozen"), {"provenance": "true"})
        build_item_accounts(clients("frozen"), accounts)
        results = run_cases(clients, cases, {"provenance": "true"}, accounts)
        doc = clients("frozen").app.openapi()  # type: ignore[attr-defined]
    answered = [(case, results[case.name]) for case in cases]
    # F06: the Dollar View cases, with provenance, on apps of their own.
    with tempfile.TemporaryDirectory() as tmp, flagged_clients(_app_factory(tmp)) as clients:
        for clock in ("frozen", "later"):
            set_flag_on(clients(clock), "dollar_view")
        results = run_cases(clients, DOLLAR_CASES, {"provenance": "true", **DOLLARS})
    answered += [(case, results[case.name]) for case in DOLLAR_CASES]
    for case, (status, content) in answered:
        assert status in (200, 201), (case.name, status)
        for carrier in carriers_of(doc, case.name, case.operation, json.loads(content)):
            for method_id, version, kwargs, outputs in calls_with_arguments(carrier.provenance):
                key = canon(kwargs)
                found.setdefault(f"{method_id}@{version}", {})[key] = {
                    "inputs": kwargs,
                    "outputs": outputs,
                }
    return {ref: list(calls.values()) for ref, calls in found.items()}


def write_vectors(only: str | None) -> int:
    import json

    from tests.provenance_curated import CURATED
    from tests.provenance_vectors import HARVEST, VECTORS, render, sha256, vector_path
    from tests.provenance_vectors import canonical as canon

    from oddvex_api.provenance import registry
    from oddvex_api.provenance.replay import plain, same

    wanted = [
        registry.get(method_id)
        for method_id in sorted(registry.CURRENT)
        if only is None or method_id == only
    ]
    wanted = [m for m in wanted if not vector_path(m.ref).exists()]
    if not wanted:
        print("every current method already has its vector file; nothing written")
        return 0
    harvested = harvest()
    VECTORS.mkdir(parents=True, exist_ok=True)
    for method in wanted:
        curated = []
        for kwargs, expect in CURATED[method.id]:
            outputs = plain(registry.run(method.id, method.version, **kwargs))
            for name, value in expect.items():
                if not same(outputs[name], plain(value)):
                    print(f"{method.ref}: {name} is {outputs[name]!r}, worked out {value!r}")
                    return 1
            curated.append({"inputs": json.loads(canon(kwargs)), "outputs": outputs})
        calls = sorted(harvested.get(method.ref, []), key=lambda c: sha256(canon(c["inputs"])))
        chosen = [json.loads(canon(call)) for call in calls[:HARVEST]]
        vector_path(method.ref).write_text(render(method.ref, curated, chosen))
        print(f"{method.ref}: {len(curated)} curated, {len(chosen)} harvested")
    return 0


def write_digests() -> int:
    import json

    from tests.provenance_vectors import DIGESTS, load_digests, seeded_digest, sha256, vector_path

    from oddvex_api.provenance import registry

    digests = load_digests()
    for (method_id, version), method in sorted(registry.REGISTRY.items()):
        if method.ref in digests:
            continue
        path = vector_path(method.ref)
        if not path.exists():
            print(f"{method.ref}: no vector file; run --vectors first")
            return 1
        digests[method.ref] = {
            "retired": False,
            "seeded_sha256": seeded_digest(method),
            "vectors_sha256": sha256(path.read_bytes()),
        }
        for older in range(1, version):
            if f"{method_id}@{older}" in digests:
                digests[f"{method_id}@{older}"]["retired"] = True
        print(f"{method.ref}: digests recorded")
    DIGESTS.write_text(json.dumps(digests, indent=1, sort_keys=True) + "\n")
    return 0


def write_builder() -> int:
    import hashlib
    import json

    from tests.scorecard_support import (
        builder_key,
        canonical,
        golden_fixture,
        golden_output,
        golden_settings,
        make_score_env,
    )

    data = ROOT / "tests" / "scorecard_data"
    digests_path = data / "builder_digests.json"
    pinned = json.loads(digests_path.read_text()) if digests_path.exists() else {}
    key = builder_key()
    if key in pinned:
        print(f"builder {key}: already pinned; a changed output needs a new rules version")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        env = make_score_env(golden_settings(f"sqlite:///{tmp}/golden.db"))
        try:
            golden_fixture(env)
            with env.session_factory() as db:
                output = golden_output(db)
        finally:
            env.engine.dispose()
    text = canonical(output)
    data.mkdir(parents=True, exist_ok=True)
    (data / f"{key.replace(':', '.')}.json").write_text(
        json.dumps(output, indent=1, sort_keys=True) + "\n"
    )
    pinned[key] = {"sha256": hashlib.sha256(text.encode()).hexdigest()}
    digests_path.write_text(json.dumps(pinned, indent=1, sort_keys=True) + "\n")
    print(f"builder {key}: pinned")
    return 0


def main(argv: list[str]) -> int:
    if "--builder" in argv:
        return write_builder()
    if "--baseline" in argv:
        return write_baseline()
    if "--statements" in argv:
        return write_statements()
    if "--vectors" in argv:
        only = argv[argv.index("--method") + 1] if "--method" in argv else None
        return write_vectors(only)
    if "--digests" in argv:
        return write_digests()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
