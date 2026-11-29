"""P0.3: the entitlements helper is the one place that decides from a plan.

Every later backlog item with a Tier asks ``oddvex_api.entitlements`` (the API dependency)
or, on web and mobile, the server's document through ``mayUse``. These scans fail when
code anywhere else reads a plan, reads one of the two entitlement flags or imports the
catalog. The uses that exist today are listed by file with their exact number of hits, so
a new hit in a listed file fails too: listing a file does not blind the scan there.

What they cannot see: a plan reached without the name ``plan`` (a destructured client
variable renamed, a value passed in under another name). Review still matters there.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
API_SRC = REPO / "services" / "api" / "src" / "oddvex_api"
CLIENT_SRC = (REPO / "apps" / "web" / "src", REPO / "apps" / "mobile" / "src")
FLAGS = frozenset({"premium_gating", "entitlement_keys"})

#: file -> number of hits allowed. Each is shown, never decided from.
PYTHON_ALLOWED = {
    # The administrator's plan route (sets it, audits before and after), the plan filter
    # of the user list and the plan shown in an administrator's user row.
    "api/admin.py": 7,
    # The flag catalog defines the two flags.
    "flags/catalog.py": 2,
}
CLIENT_ALLOWED = {
    # The administrator's plan control and user list (show and set a plan).
    "apps/web/src/components/app/admin-controls.tsx": 1,
    "apps/web/src/app/app/admin/users/page.tsx": 4,
    # Settings shows the plan's name.
    "apps/web/src/app/app/settings/page.tsx": 2,
    "apps/mobile/src/screens/settings.tsx": 2,
    # The warnings shown beside the two flags on the administrator's flag page.
    "apps/web/src/lib/admin.ts": 2,
    # A type (``User['plan']``), not a value.
    "apps/mobile/src/api/types.ts": 1,
}


class _Finder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.hits: list[tuple[int, str]] = []

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == "plan" and isinstance(node.ctx, ast.Load):
            self.hits.append((node.lineno, "reads .plan"))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if (
            isinstance(node.func, ast.Name)
            and node.func.id in {"getattr", "attrgetter"}
            and any(isinstance(a, ast.Constant) and a.value == "plan" for a in node.args)
        ):
            self.hits.append((node.lineno, "reads plan by name"))
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if node.value in FLAGS:
            self.hits.append((node.lineno, f"names the flag {node.value}"))

    def visit_Subscript(self, node: ast.Subscript) -> None:
        key = node.slice
        if isinstance(key, ast.Constant) and key.value == "plan":
            self.hits.append((node.lineno, 'reads ["plan"]'))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if module.endswith("entitlements.catalog") or (
            module.endswith("entitlements") and any(a.name == "catalog" for a in node.names)
        ):
            self.hits.append((node.lineno, "imports the entitlement catalog"))

    def visit_Import(self, node: ast.Import) -> None:
        if any(a.name.endswith("entitlements.catalog") for a in node.names):
            self.hits.append((node.lineno, "imports the entitlement catalog"))


def _python_hits() -> dict[str, list[tuple[int, str]]]:
    found: dict[str, list[tuple[int, str]]] = {}
    for path in sorted(API_SRC.rglob("*.py")):
        relative = path.relative_to(API_SRC).as_posix()
        if relative.startswith("entitlements/"):
            continue
        finder = _Finder()
        finder.visit(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        if finder.hits:
            found[relative] = finder.hits
    return found


_CLIENT_PATTERNS = (
    (re.compile(r"\.plan\b"), "reads .plan"),
    (re.compile(r"""\[\s*["']plan["']\s*\]"""), 'reads ["plan"]'),
    (re.compile(r"\b(?:premium_gating|entitlement_keys)\b"), "names an entitlement flag"),
)


def _is_test(path: Path) -> bool:
    return ".test." in path.name or "test" in path.parts or "__tests__" in path.parts


def _client_hits() -> dict[str, list[tuple[int, str]]]:
    found: dict[str, list[tuple[int, str]]] = {}
    for root in CLIENT_SRC:
        for path in sorted([*root.rglob("*.ts"), *root.rglob("*.tsx")]):
            if _is_test(path.relative_to(root)):
                continue
            relative = path.relative_to(REPO).as_posix()
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for pattern, what in _CLIENT_PATTERNS:
                    for _ in pattern.finditer(line):
                        found.setdefault(relative, []).append((number, what))
    return found


def _unexpected(hits: dict[str, list[tuple[int, str]]], allowed: dict[str, int]) -> list[str]:
    problems = []
    for file, found in hits.items():
        if len(found) != allowed.get(file, 0):
            lines = ", ".join(f"line {n}: {what}" for n, what in found)
            problems.append(f"{file} ({len(found)} hits, {allowed.get(file, 0)} allowed): {lines}")
    for file, count in allowed.items():
        if file not in hits and count:
            problems.append(f"{file}: listed with {count} hits but has none; update the list")
    return problems


def test_no_plan_rule_outside_the_entitlements_package() -> None:
    """Decide with ``Entitlements.check``/``require``/``require_entitlement`` instead."""
    assert _unexpected(_python_hits(), PYTHON_ALLOWED) == []


def test_no_plan_rule_in_a_client() -> None:
    """Decide with ``mayUse(document, feature, league?)`` instead."""
    assert _unexpected(_client_hits(), CLIENT_ALLOWED) == []


def test_the_scans_see_what_they_look_for() -> None:
    """The scans would catch the likeliest ways to put a rule in the wrong place."""
    for source, what in (
        ("if user.plan == 'premium':\n    pass", "reads .plan"),
        ("LIMITS[user.plan]", "reads .plan"),
        ("match user.plan:\n    case 'pro':\n        pass", "reads .plan"),
        ("getattr(user, 'plan')", "reads plan by name"),
        ("row['plan']", 'reads ["plan"]'),
        ("flags.is_enabled(db, 'premium_gating')", "names the flag premium_gating"),
        ("require_flag('entitlement_keys')", "names the flag entitlement_keys"),
        ("from ..entitlements import catalog", "imports the entitlement catalog"),
        ("from oddvex_api.entitlements.catalog import CATALOG", "imports the entitlement catalog"),
    ):
        finder = _Finder()
        finder.visit(ast.parse(source))
        assert [w for _, w in finder.hits] == [what], source
    # A loop variable or a keyword argument named plan is not a read of a plan.
    finder = _Finder()
    finder.visit(ast.parse("for plan in plans:\n    show(plan=plan)\nuser.plan = 'free'"))
    assert finder.hits == []
    lines = [
        "if (user.plan === 'pro') {}",
        "PLAN_NAMES[session.user?.plan]",
        "const p = me['plan'];",
        "flags.premium_gating",
    ]
    found = Counter(
        what for line in lines for pattern, what in _CLIENT_PATTERNS for _ in pattern.finditer(line)
    )
    assert found == {"reads .plan": 2, 'reads ["plan"]': 1, "names an entitlement flag": 1}
    assert not any(
        p.search("const plans = loadPlans(); for (const plan of plans) {}")
        for p, _ in _CLIENT_PATTERNS
    )
