"""P0.2: the registry of named, versioned methods, and what stops a calculation from
changing without a new version.

Guards: every method reproduces its committed vectors (curated and harvested cases); its
seeded cases match their digest; the vector files match theirs; no version of a stored
method is ever removed. CI adds ``scripts/check_method_digests.py``, which fails a pull
request that changes or removes a digest of its base branch.
"""

from __future__ import annotations

import ast
import json
import random
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from oddvex_api.provenance import codecs, methods, registry, samplers
from oddvex_api.provenance.replay import plain, same

from .provenance_vectors import (
    MAX_VECTOR_BYTES,
    VECTORS,
    canonical,
    load_digests,
    seeded_digest,
    sha256,
    vector_path,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
METHODOLOGY = Path(__file__).resolve().parents[1] / "docs" / "QUANT_METHODOLOGY.md"


def _vector_cases(ref: str) -> list[dict[str, Any]]:
    data = json.loads(vector_path(ref).read_text())
    return [*data["curated"], *data["harvested"]]


def _vector_failures(method: registry.Method) -> list[str]:
    failures = []
    for index, case in enumerate(_vector_cases(method.ref)):
        outputs = plain(registry.run(method.id, method.version, **case["inputs"]))
        if not same(outputs, case["outputs"]):
            failures.append(f"{method.ref} case {index}")
    return failures


# ------------------------------------------------------------------ guard 1
def test_every_registered_method_reproduces_its_vectors() -> None:
    failures = [f for method in registry.REGISTRY.values() for f in _vector_failures(method)]
    assert failures == []


def test_vectors_hold_enough_cases() -> None:
    for method in registry.REGISTRY.values():
        data = json.loads(vector_path(method.ref).read_text())
        assert len(data["curated"]) >= 5, method.ref
        assert data["method"] == method.id and data["version"] == method.version


# ------------------------------------------------------------------ guard 2
def test_seeded_outputs_match_their_digest() -> None:
    digests = load_digests()
    wrong = [
        method.ref
        for method in registry.REGISTRY.values()
        if digests[method.ref]["seeded_sha256"] != seeded_digest(method)
    ]
    assert wrong == []


# ------------------------------------------------------------------ guard 3
def test_vector_files_match_their_digests() -> None:
    digests = load_digests()
    registered = {method.ref for method in registry.REGISTRY.values()}
    assert set(digests) == registered
    files = {path.stem for path in VECTORS.glob("*.json")}
    assert files == registered
    for ref, entry in digests.items():
        assert entry["vectors_sha256"] == sha256(vector_path(ref).read_bytes()), ref
        assert set(entry) == {"vectors_sha256", "seeded_sha256", "retired"}, ref
    by_id: dict[str, list[int]] = {}
    for method_id, version in registry.REGISTRY:
        by_id.setdefault(method_id, []).append(version)
    for method_id, versions in by_id.items():
        assert sorted(versions) == list(range(1, len(versions) + 1)), method_id
        current = registry.CURRENT[method_id]
        assert current == max(versions), method_id
        assert not digests[f"{method_id}@{current}"]["retired"], method_id
        for older in versions[:-1]:
            assert digests[f"{method_id}@{older}"]["retired"], method_id
    assert sum(path.stat().st_size for path in VECTORS.glob("*.json")) <= MAX_VECTOR_BYTES


# ------------------------------------------------------------------ guard 5
def test_no_version_of_a_stored_method_is_removed() -> None:
    """Every pinned version stays registered (a stored record names it), and the stored
    methods are exactly the four that write a bet's columns and the open scorecards' record
    (F12)."""
    for ref in load_digests():
        method_id, version = ref.rsplit("@", 1)
        assert (method_id, int(version)) in registry.REGISTRY, ref
    stored = {m.id for m in registry.REGISTRY.values() if m.stored}
    assert stored == {
        "tracker.parlay_price",
        "tracker.settle_single",
        "tracker.settle_parlay",
        "tracker.imported_settlement",
        "scorecard.value_flag",
    }


def test_the_digest_check_refuses_a_changed_or_removed_digest() -> None:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import check_method_digests as check
    finally:
        sys.path.remove(str(SCRIPTS))
    base = {"a@1": {"vectors_sha256": "x", "seeded_sha256": "y", "retired": False}}
    assert check.problems(base, base) == []
    assert check.problems(base, {}) == ["a@1: removed"]
    changed = {"a@1": {**base["a@1"], "seeded_sha256": "z"}}
    assert check.problems(base, changed) != []
    retired = {"a@1": {**base["a@1"], "retired": True}}
    assert check.problems(base, retired) == []
    assert check.problems(retired, base) != []


def test_the_digest_check_fails_on_a_git_error_and_passes_only_on_a_missing_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A base that git cannot read, or a file it lists but cannot show, fails the check;
    only a readable base without the file (the first pull request) passes unchecked."""
    import subprocess

    sys.path.insert(0, str(SCRIPTS))
    try:
        import check_method_digests as check
    finally:
        sys.path.remove(str(SCRIPTS))

    def answers(**by_command: tuple[int, str]) -> Any:
        def git(*args: str) -> subprocess.CompletedProcess[str]:
            code, out = by_command.get(args[0].replace("-", "_"), (0, ""))
            return subprocess.CompletedProcess(["git", *args], code, out, "boom")

        return git

    commit = (0, "abc123\n")
    listed = (0, check.RELATIVE + "\n")
    cases = {
        "unreadable base": (answers(rev_parse=(1, "")), 1),
        "ls-tree error": (answers(rev_parse=commit, ls_tree=(128, "")), 1),
        "show error": (answers(rev_parse=commit, ls_tree=listed, show=(128, "")), 1),
        "no file on the base": (answers(rev_parse=commit, ls_tree=(0, "")), 0),
        "same digests": (
            answers(
                rev_parse=commit,
                ls_tree=listed,
                show=(0, (check.ROOT / "tests/provenance_data/method_digests.json").read_text()),
            ),
            0,
        ),
        "a removed digest": (
            answers(rev_parse=commit, ls_tree=listed, show=(0, '{"gone@1": {}}')),
            1,
        ),
    }
    for name, (git, expected) in cases.items():
        monkeypatch.setattr(check, "git", git)
        assert check.main(["--base", "FETCH_HEAD"]) == expected, name
    capsys.readouterr()


# ------------------------------------------------------------------ guard 6
@contextmanager
def _patched(method_id: str, fn: Any) -> Iterator[registry.Method]:
    original = registry.get(method_id)
    patched = registry.Method(
        original.id,
        original.version,
        fn,
        original.inputs,
        original.outputs,
        original.summary,
        original.sample,
        original.stored,
    )
    registry.REGISTRY[(method_id, original.version)] = patched
    try:
        yield patched
    finally:
        registry.REGISTRY[(method_id, original.version)] = original


def test_a_changed_calculation_without_a_bump_fails() -> None:
    from oddvex_api.quant import market as quant_market

    def nudged(quotes: Any) -> dict[str, Any]:
        out = quant_market.hold(quotes)
        out["holds"] = [h + 1e-9 for h in out["holds"]]
        return out

    with _patched("odds.hold", nudged) as method:
        assert _vector_failures(method)
        assert load_digests()[method.ref]["seeded_sha256"] != seeded_digest(method)

    def last_book_wins(quotes: Any, clock: Any, market: str) -> dict[str, Any]:
        return quant_market.best_prices(list(reversed(quotes)), clock, market)

    with _patched("odds.best_prices", last_book_wins) as method:
        assert _vector_failures(method)
        assert load_digests()[method.ref]["seeded_sha256"] != seeded_digest(method)


def test_an_unknown_method_or_version_fails_closed() -> None:
    with pytest.raises(registry.UnknownMethod):
        registry.get("odds.hold", 99)
    with pytest.raises(registry.UnknownMethod):
        registry.get("odds.unknown")
    with pytest.raises(ValueError):
        registry.register(registry.get("odds.hold"))


# --------------------------------------------------------- samplers, documents
def test_samplers_draw_only_through_random() -> None:
    """``rng.random()`` is the one sequence Python keeps stable across versions, so a digest
    cannot move with a Python upgrade."""
    for module in (samplers, methods):
        tree = ast.parse(Path(module.__file__ or "").read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "rng"
            ):
                assert node.attr == "random", (module.__name__, node.attr, node.lineno)
    rng = random.Random(1)
    for method in registry.REGISTRY.values():
        assert json.loads(canonical(method.sample(rng))) is not None


def test_methodology_document_lists_every_registered_method() -> None:
    text = METHODOLOGY.read_text()
    for method in registry.REGISTRY.values():
        assert f"`{method.ref}`" in text, method.ref


def test_every_method_has_a_plain_summary() -> None:
    banned = ("lock", "guaranteed", "can't lose", "risk-free", "sure thing", "win either way")
    for method in registry.REGISTRY.values():
        assert method.summary.endswith("."), method.ref
        assert not any(word in method.summary.lower() for word in banned), method.ref


def test_quant_imports_only_the_standard_library() -> None:
    allowed = set(sys.stdlib_module_names)
    for path in (SRC / "quant").glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in allowed, (path.name, name)
        source = path.read_text()
        for forbidden in ("datetime.now", "utcnow", "time.time(", "open("):
            assert forbidden not in source, (path.name, forbidden)


#: Modules that build in-scope numbers: their arithmetic lives in registered methods.
_BUILDERS = (
    "board.py",
    "bets/service.py",
    "bets/analytics.py",
    "api/quant_routes.py",
    "sync/service.py",
    "checkbet/pricing.py",
    "records/service.py",
    "records/statements.py",
    "records/export.py",
    "records/pdf.py",
    "onboarding/proposal.py",
    "bettags/results.py",
)
_NUMERIC_QUANT = {
    "no_vig",
    "expected_value",
    "closing_line_value",
    "combine_parlay",
    "settle_bet",
    "settle_parlay",
    "hit_rate",
    "wilson_interval",
    "payout",
    "profit",
    "roi",
    "implied_probability",
    "probability_to_decimal",
    "best_price_vs_consensus",
}


def test_no_arithmetic_outside_methods() -> None:
    problems = []
    for relative in _BUILDERS:
        path = SRC / relative
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("round", "sum")
            ):
                problems.append(f"{relative}:{node.lineno} {node.func.id}(")
            if isinstance(node, ast.Import | ast.ImportFrom):
                module = getattr(node, "module", "") or ""
                names = {alias.name for alias in node.names}
                if module.split(".")[0] == "statistics" or "statistics" in names:
                    problems.append(f"{relative}:{node.lineno} statistics")
                if "quant" in module and names & _NUMERIC_QUANT:
                    problems.append(f"{relative}:{node.lineno} imports {names & _NUMERIC_QUANT}")
    assert problems == []


# -------------------------------------------------------------------- codecs
_TIMES = st.datetimes(
    min_value=__import__("datetime").datetime(2000, 1, 1),
    max_value=__import__("datetime").datetime(2100, 1, 1),
    timezones=st.just(__import__("datetime").UTC),
)


@settings(max_examples=60, deadline=None, derandomize=True)
@given(moment=_TIMES)
def test_codecs_round_trip(moment: Any) -> None:
    from datetime import datetime
    from decimal import Decimal

    from pydantic import TypeAdapter

    text = codecs.iso(moment)
    assert text is not None and datetime.fromisoformat(text) == moment
    assert text == TypeAdapter(datetime).dump_python(moment, mode="json")
    assert plain(text) == text
    value = Decimal(moment.microsecond) / Decimal(1_000_000)
    assert Decimal(codecs.number(value) or "0") == value
    assert codecs.number(None) is None and codecs.iso(None) is None
