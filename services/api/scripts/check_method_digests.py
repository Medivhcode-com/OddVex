#!/usr/bin/env python
"""Fail when a pull request changes or removes a method digest that exists on its base.

    python scripts/check_method_digests.py --base FETCH_HEAD

Compares ``tests/provenance_data/method_digests.json`` in the working tree with the same
file at the base revision (``git show <base>:...``). Every ``id@version`` of the base must
still be there with the same ``vectors_sha256`` and ``seeded_sha256``; ``retired`` may only
change from false to true. A changed calculation therefore needs a new version (P0.2,
``docs/features/p0-2.md``). It passes when the base revision exists and has no such file
(the first pull request), and fails on any other git error: a base that cannot be read, a
failed fetch, or a file the base has but cannot be shown.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = ROOT.parent.parent
RELATIVE = "services/api/tests/provenance_data/method_digests.json"


def problems(base: dict[str, Any], head: dict[str, Any]) -> list[str]:
    found = []
    for ref, old in sorted(base.items()):
        new = head.get(ref)
        if new is None:
            found.append(f"{ref}: removed")
            continue
        for key in ("vectors_sha256", "seeded_sha256"):
            if new.get(key) != old.get(key):
                found.append(f"{ref}: {key} changed; register a new version instead")
        if old.get("retired") and not new.get("retired"):
            found.append(f"{ref}: retired may not change back to false")
    return found


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """``git`` run at the repository root."""
    return subprocess.run(
        ["git", *args], cwd=REPOSITORY, capture_output=True, text=True, check=False
    )


def base_digests(base_rev: str) -> tuple[dict[str, Any] | None, str | None]:
    """The digests at ``base_rev``: ``(digests, None)``, ``(None, None)`` when the base has
    no such file, or ``(None, error)`` when git cannot tell."""
    commit = git("rev-parse", "--verify", "--quiet", f"{base_rev}^{{commit}}")
    if commit.returncode != 0:
        return None, f"the base revision {base_rev!r} cannot be read"
    listed = git("ls-tree", "--name-only", commit.stdout.strip(), "--", RELATIVE)
    if listed.returncode != 0:
        return None, f"git ls-tree failed: {listed.stderr.strip()}"
    if listed.stdout.strip() != RELATIVE:
        return None, None
    shown = git("show", f"{commit.stdout.strip()}:{RELATIVE}")
    if shown.returncode != 0:
        return None, f"git show failed: {shown.stderr.strip()}"
    return json.loads(shown.stdout), None


def main(argv: list[str]) -> int:
    if "--base" not in argv:
        print(__doc__, file=sys.stderr)
        return 2
    base_rev = argv[argv.index("--base") + 1]
    base, error = base_digests(base_rev)
    if error is not None:
        print(f"method digests: {error}", file=sys.stderr)
        return 1
    if base is None:
        print(f"no method digests at {base_rev}: nothing to compare")
        return 0
    head = json.loads((ROOT / "tests" / "provenance_data" / "method_digests.json").read_text())
    found = problems(base, head)
    for line in found:
        print(line, file=sys.stderr)
    if not found:
        print(f"method digests: every digest of {base_rev} is unchanged")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
