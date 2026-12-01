"""P0.6 "Done when": CI fails on a seeded banned phrase.

Each test builds a small tree in a temporary directory (nothing with a banned phrase is
committed), runs the guard on it exactly as CI runs it (a subprocess, ``--root``), and
checks the exit code and the reported location. Run with:

    python3 -m unittest discover -s scripts/copy_guard -p "test_*.py"
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUARD = HERE / "copy_guard.py"
REPO = HERE.parents[1]

CLEAN = {
    "services/api/src/oddvex_api/__init__.py": 'GREETING = "Compare prices before you bet."\n',
    "services/api/openapi.json": json.dumps({"info": {"description": "Odds comparison."}}),
    "apps/web/src/app/page.tsx": "export default function Page() {\n  return <p>Hello</p>;\n}\n",
    "apps/mobile/src/screen.tsx": "export function Screen() {\n  return <Text>Hello</Text>;\n}\n",
    "apps/mobile/app.json": json.dumps({"expo": {"name": "OddVex"}}),
}

#: (phrase reported, text as written). Variants of spelling, case, apostrophes and hyphens.
VARIANTS = [
    ("lock", "Tonight's LOCK"),
    ("lock", "Three locks for Sunday"),
    ("lock", "A lock."),
    ("guaranteed", "Guaranteed profit"),
    ("can't lose", "You can't lose"),
    ("can't lose", "You can’t lose"),
    ("can't lose", "You cannot lose"),
    ("risk-free", "A risk-free bet"),
    ("risk-free", "Risk free"),
    ("risk-free", "risk‑free"),  # non-breaking hyphen
    ("risk-free", "risk—free"),  # em dash
    ("risk-free", "risk­free"),  # soft hyphen
    ("sure thing", "Two sure things"),
    ("win either way", "You win either way"),
    # Hyphenated (adjectival) forms: the most common way the slang is written.
    ("lock", "Our lock-of-the-day: Lakers"),
    ("lock", "LOCK-OF-THE-WEEK"),
    ("lock", "Today's mega-lock"),
    ("lock", "Super-lock pick"),
    ("lock", "A lock-solid pick"),
    ("can't lose", "Can't-lose parlay"),
    ("can't lose", "a can’t-lose bet"),
    ("can't lose", "It can-not-lose"),
    ("sure thing", "sure-thing parlay"),
    ("win either way", "win-either-way hedge"),
    ("win either way", "You win either-way"),
    # Compatibility letters and invisible characters.
    ("lock", "Ｌｏｃｋ of the day"),  # full-width letters
    ("guaranteed", "gu\u200baranteed"),  # a zero-width space inside the word
    ("sure thing", "sure\u200bthing"),  # a zero-width space between the words
    ("lock", "\uff2c\uff2f\uff23\uff2b"),  # only full-width letters: no ASCII letter in the string at all
    ("guaranteed", "\uff27\uff35\uff21\uff32\uff21\uff2e\uff34\uff25\uff25\uff24"),
    # A compatibility symbol touching the phrase: its compatibility form (\u2122 -> TM,
    # \u00b9 -> 1, \u2026 -> ...) must not join onto the word and hide it.
    ("lock", "LOCK\u2122"),
    ("lock", "Locks\u2122 of the week"),
    ("lock", "The Lock&trade; pick"),  # an HTML entity, decoded first
    ("lock", "Tonight\u2026LOCK"),
    ("guaranteed", "Guaranteed\u2122 returns"),
    ("guaranteed", "Guaranteed\u00b2"),  # a footnote mark
    ("risk-free", "risk-free\u00b9"),
    ("sure thing", "Sure Thing\u2122"),
    ("sure thing", "Sure thing\u00b9"),
    ("can't lose", "Can't Lose\u2122"),
    # A word that only ends in the letters of a technical exclusion (row, table).
    ("lock", "Tomorrow lock: Chiefs -3"),
    ("lock", "Notable lock of the week"),
    ("lock", "Our most profitable lock"),
    ("lock", "A narrow lock"),
    # Punctuation between the words: a comma, a spaced hyphen, a run of dots.
    ("win either way", "You win, either way."),
    ("win either way", "Hedge it: win - either way"),
    ("win either way", "win \u2014 either way"),  # a spaced em dash
    ("can't lose", "You can't, lose"),
    ("can't lose", "You can't - lose"),
    ("sure thing", "a sure - thing"),
    ("risk-free", "risk - free"),
    ("lock", "Tonight...lock of the day"),
]


def _python_literal(text: str) -> str:
    return json.dumps(text)


def seeded(kind: str, text: str) -> tuple[str, str, int]:
    """(path, file content, line of the seeded text) for one kind of user-facing string."""
    js = json.dumps(text, ensure_ascii=False)  # JSX attributes do not read escapes
    entity = text.replace("'", "&apos;").replace("’", "&rsquo;")
    files = {
        "api-constant": (
            "services/api/src/oddvex_api/messages.py",
            f'"""Messages."""\n\nMESSAGE = {_python_literal(text)}\n',
            3,
        ),
        "api-fstring": (
            "services/api/src/oddvex_api/notify.py",
            f"def body(name: str) -> str:\n    return f\"{{name}}: {text.replace(chr(34), '')}\"\n",
            2,
        ),
        "openapi": (
            "services/api/openapi.json",
            json.dumps({"paths": {"/v1/x": {"get": {"description": text}}}}, indent=1),
            5,
        ),
        "web-jsx-text": (
            "apps/web/src/app/promo.tsx",
            f"export function Promo() {{\n  return (\n    <p>\n      {entity}\n    </p>\n  );\n}}\n",
            4,
        ),
        "web-aria-label": (
            "apps/web/src/components/badge.tsx",
            f"export function Badge() {{\n  return <span aria-label={js}>!</span>;\n}}\n",
            2,
        ),
        "web-string": ("apps/web/src/lib/copy.ts", f"export const HEADLINE = {js};\n", 1),
        "web-template": (
            "apps/web/src/lib/template.ts",
            f"export const line = (n: number) => `${{n}} {text.replace('`', '')}`;\n",
            1,
        ),
        "mobile-jsx-text": (
            "apps/mobile/src/promo.tsx",
            f"export function Promo() {{\n  return <Text>{entity}</Text>;\n}}\n",
            2,
        ),
        "mobile-a11y-label": (
            "apps/mobile/src/badge.tsx",
            f"export function Badge() {{\n  return <View accessibilityLabel={js} />;\n}}\n",
            2,
        ),
        "web-component-prop": (
            "apps/web/src/components/watch.tsx",
            f"export function Watch() {{\n  return <WatchButton name={js} eventId=\"e1\" />;\n}}\n",
            2,
        ),
        "mobile-component-prop": (
            "apps/mobile/src/odds.tsx",
            f"export function Odds() {{\n  return <OddsFormatChoice name={js} type={js} id={js} />;\n}}\n",
            2,
        ),
        "mobile-app-json": (
            "apps/mobile/app.json",
            json.dumps({"expo": {"name": "OddVex", "description": text}}, indent=1),
            4,
        ),
    }
    return files[kind]


KINDS = [
    "api-constant",
    "api-fstring",
    "openapi",
    "web-jsx-text",
    "web-aria-label",
    "web-string",
    "web-template",
    "mobile-jsx-text",
    "mobile-a11y-label",
    "web-component-prop",
    "mobile-component-prop",
    "mobile-app-json",
]


class Tree:
    def __init__(self, files: dict[str, str] | None = None, allow: list[dict[str, str]] | None = None):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        for path, content in {**CLEAN, **(files or {})}.items():
            self.write(path, content)
        if allow is not None:
            self.write("scripts/copy_guard/allow.json", json.dumps(allow))

    def write(self, path: str, content: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def run(self, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(GUARD), "--root", str(self.root)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def close(self) -> None:
        self._dir.cleanup()


class SeededPhrasesFail(unittest.TestCase):
    def test_a_clean_tree_passes(self) -> None:
        tree = Tree()
        try:
            result = tree.run()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        finally:
            tree.close()

    def test_each_phrase_fails_in_each_kind_of_string(self) -> None:
        """Every kind of user-facing string, seeded alone: exit 1 and the location named."""
        for kind in KINDS:
            with self.subTest(kind=kind):
                path, content, line = seeded(kind, "Tonight's lock")
                tree = Tree({path: content})
                try:
                    result = tree.run()
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn(f'{path}:{line}: "lock"', result.stdout)
                finally:
                    tree.close()

    def test_every_variant_is_caught_in_every_kind(self) -> None:
        """One tree: each variant in each kind of string, one file per pair. Every pair
        must be reported at its own path and line with the right phrase."""
        files: dict[str, str] = {}
        expected: set[str] = set()
        for kind in KINDS:
            for index, (phrase, text) in enumerate(VARIANTS):
                path, content, line = seeded(kind, text)
                if path.endswith(".json"):
                    continue  # one document each; checked below with every variant at once
                folder, name = path.rsplit("/", 1)
                unique = f"{folder}/v{index}_{name}"
                files[unique] = content
                expected.add(f'{unique}:{line}: "{phrase}"')
        files["services/api/openapi.json"] = json.dumps(
            {"x": [text for _, text in VARIANTS]}, indent=1
        )
        files["apps/mobile/app.json"] = json.dumps(
            {"expo": {"name": "OddVex", "strings": [text for _, text in VARIANTS]}}, indent=1
        )
        for index, (phrase, _) in enumerate(VARIANTS):
            expected.add(f'services/api/openapi.json:{index + 3}: "{phrase}"')
            expected.add(f'apps/mobile/app.json:{index + 5}: "{phrase}"')
        tree = Tree(files)
        try:
            result = tree.run()
            self.assertEqual(result.returncode, 1)
            reported = {
                re.sub(r' in ".*$', "", row) for row in result.stdout.splitlines() if '" in "' in row
            }
            self.assertEqual(sorted(expected - reported), [])
        finally:
            tree.close()

    def test_other_files_in_the_app_folders_are_read(self) -> None:
        """JSON, JavaScript, SVG and CSS files under the apps' src are scanned, and a quoted
        property name with a space in it (a FAQ map) reads as text."""
        files = {
            "apps/web/src/content/faq.json": json.dumps({"q": "Is it a sure thing?"}, indent=1),
            "apps/mobile/src/copy.json": json.dumps({"t": "Lock of the day"}, indent=1),
            "apps/web/src/lib/legacy.js": 'export const T = "A risk-free bet";\n',
            "apps/web/src/lib/legacy.mjs": 'export const T = "Guaranteed";\n',
            # JSX in a .jsx or a .js file is read as JSX (not a parse error).
            "apps/web/src/lib/widget.jsx": "export const W = () => <p>Lock of the day</p>;\n",
            "apps/mobile/src/widget.js": "export const W = () => <Text>A sure thing</Text>;\n",
            "apps/web/src/app/badge.svg": '<svg xmlns="http://www.w3.org/2000/svg"><title>Lock of the day</title></svg>',
            "apps/web/src/app/promo.css": '.promo::after {\n  content: "Can\'t lose";\n}\n',
            "apps/web/src/lib/faq.ts": 'export const FAQ = {\n  "Is this a sure thing?": "No.",\n};\n',
        }
        tree = Tree(files)
        try:
            result = tree.run()
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            for expected in (
                'apps/web/src/content/faq.json:2: "sure thing"',
                'apps/mobile/src/copy.json:2: "lock"',
                'apps/web/src/lib/legacy.js:1: "risk-free"',
                'apps/web/src/lib/legacy.mjs:1: "guaranteed"',
                'apps/web/src/lib/widget.jsx:1: "lock"',
                'apps/mobile/src/widget.js:1: "sure thing"',
                'apps/web/src/app/badge.svg:1: "lock"',
                'apps/web/src/app/promo.css:2: "can\'t lose"',
                'apps/web/src/lib/faq.ts:2: "sure thing"',
            ):
                self.assertIn(expected, result.stdout)
        finally:
            tree.close()

    def test_a_phrase_across_a_line_break_in_jsx_is_caught(self) -> None:
        content = "export function P() {\n  return (\n    <p>\n      You win\n      either way\n    </p>\n  );\n}\n"
        tree = Tree({"apps/web/src/app/p.tsx": content})
        try:
            result = tree.run()
            self.assertEqual(result.returncode, 1)
            self.assertIn('apps/web/src/app/p.tsx:4: "win either way"', result.stdout)
        finally:
            tree.close()


class OrdinaryWordsPass(unittest.TestCase):
    def test_ordinary_words_and_code_pass(self) -> None:
        python = '''"""A docstring may say lock, guaranteed and risk-free: it is not sent to users."""
import re
import threading

_LOCK = threading.Lock()
WORDS = ["block", "clock", "unlock", "locked", "locker", "Blocked by a moderator"]
TECHNICAL = [
    "Waiting for the database lock",
    "An advisory lock is held",
    "Row lock timeout",
    "Turn off the lock screen",
    "A table lock",
    "a row lock",
    "Release the screen-lock",
    "Two database locks",
    "ROW LOCK™ wait",
    "Locked out? Reset the sign-in lock",
    "Account lock after five attempts",
]
ORDINARY = [
    "Sure, things change before kickoff",  # a comma after "sure" is not "sure thing"
    "No risk, free to cancel",  # nor after "risk"
    "You win. Either way, the result is recorded",  # a full stop ends the sentence
    "Blocks™ and Clocks™",  # a symbol after another word
    "pnpm.lock and yarn.lock",  # file names
    "Odds ¹ apply",
]
IDENTIFIERS = ["pick_locked", "guaranteed_outcome", "risk_free_rate", "lock_id"]
PATTERN = re.compile(r"\\bsure thing\\b|\\block\\b")  # a runtime filter spells what it catches


def f() -> None:
    # A comment can say sure thing and win either way.
    _LOCK.acquire()
    lock()
'''
        web = '''import { lockIcon } from "./lock";
import type { X } from "./guaranteed";
type Kind = "lock" | "open";
const style = { lock: 1 };
const map = { "lock": 1, "lock-screen": 2 };
// win either way
/* risk-free */
export function P({ k }: { k: Kind }) {
  return (
    <div className="lock-icon" data-testid="lock" key="lock" id="lock">
      {/* guaranteed */}
      <p>Unlock the full board. The clock is running. Turn off the lock-screen.</p>
      <input name="lock" type="lock" id="lock" />
      <Field className="lock-icon" style="lock" href="/lock" testID="lock" />
    </div>
  );
}
'''
        tree = Tree(
            {
                "services/api/src/oddvex_api/words.py": python,
                "apps/web/src/app/words.tsx": web,
                "apps/web/src/app/words.test.tsx": 'test("lock", () => "risk-free");\n',
                "apps/mobile/src/test/banned-copy.ts": 'export const BANNED = ["lock"];\n',
            }
        )
        try:
            result = tree.run()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        finally:
            tree.close()


class Exemptions(unittest.TestCase):
    PATH = "apps/web/src/lib/copy.ts"

    def _tree(self, text: str, allow: list[dict[str, str]]) -> Tree:
        return Tree({self.PATH: f"export const A = {json.dumps(text)};\n"}, allow=allow)

    def test_an_exemption_silences_only_its_exact_text_in_its_file(self) -> None:
        entry = {
            "path": self.PATH,
            "phrase": "lock",
            "excerpt": "We don't sell locks",
            "reason": "States the rule in the negative.",
        }
        tree = self._tree("We don’t sell locks.", [entry])
        try:
            self.assertEqual(tree.run().returncode, 0)
            tree.write(self.PATH, 'export const A = "We don’t sell locks."; export const B = "A lock.";\n')
            result = tree.run()
            self.assertEqual(result.returncode, 1)
            self.assertIn(f'{self.PATH}:1: "lock" in "a lock."', result.stdout)
        finally:
            tree.close()
        other = self._tree("We don't sell locks.", [{**entry, "path": "apps/web/src/lib/other.ts"}])
        try:
            self.assertEqual(other.run().returncode, 1)
        finally:
            other.close()

    def test_an_unused_exemption_fails(self) -> None:
        tree = self._tree(
            "Compare prices.",
            [{"path": self.PATH, "phrase": "lock", "excerpt": "no locks", "reason": "Old copy."}],
        )
        try:
            result = tree.run()
            self.assertEqual(result.returncode, 1)
            self.assertIn("exemption matches nothing", result.stdout)
        finally:
            tree.close()

    def test_an_exemption_without_a_reason_cannot_be_read(self) -> None:
        tree = self._tree(
            "No locks.",
            [{"path": self.PATH, "phrase": "lock", "excerpt": "No locks", "reason": " "}],
        )
        try:
            self.assertEqual(tree.run().returncode, 2)
        finally:
            tree.close()


class CannotScanIsNeverClean(unittest.TestCase):
    def _expect_2(self, tree: Tree, env: dict[str, str] | None = None) -> None:
        try:
            result = tree.run(env)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("cannot scan", result.stderr)
        finally:
            tree.close()

    def test_a_missing_scope(self) -> None:
        tree = Tree()
        (tree.root / "apps/mobile/src/screen.tsx").unlink()
        (tree.root / "apps/mobile/src").rmdir()
        self._expect_2(tree)

    def test_a_scope_with_no_files(self) -> None:
        tree = Tree()
        (tree.root / "apps/web/src/app/page.tsx").unlink()
        self._expect_2(tree)

    def test_a_kind_of_file_the_guard_cannot_read(self) -> None:
        for path in ("apps/web/src/content/copy.md", "apps/mobile/src/strings.yaml", "apps/web/src/NOTES"):
            with self.subTest(path=path):
                self._expect_2(Tree({path: "Lock of the day\n"}))

    def test_files_that_do_not_parse(self) -> None:
        for path, content in (
            ("services/api/src/oddvex_api/broken.py", "def (:\n"),
            ("apps/web/src/app/broken.tsx", "export const A = <p>;\n"),
            ("services/api/openapi.json", "{not json"),
            ("apps/web/src/app/broken.svg", "<svg><title>x</svg>"),
        ):
            with self.subTest(path=path):
                self._expect_2(Tree({path: content}))

    def test_without_node(self) -> None:
        with tempfile.TemporaryDirectory() as empty:  # a PATH on which there is no node
            self._expect_2(Tree(), {**os.environ, "PATH": empty})


class TheRepository(unittest.TestCase):
    def test_the_product_text_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, str(GUARD)], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_ci_runs_the_guard_and_its_tests(self) -> None:
        workflow = (REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        start = workflow.index("\n  copy-guard:\n")
        end = workflow.find("\n  ", start + 1)
        while end != -1 and workflow[end + 3 : end + 4] == " ":
            end = workflow.find("\n  ", end + 1)
        job = workflow[start : end if end != -1 else len(workflow)]
        self.assertIn('python3 -m unittest discover -s scripts/copy_guard -p "test_*.py"', job)
        self.assertIn("python3 scripts/copy_guard/copy_guard.py", job)
        self.assertNotIn("continue-on-error", job)
        self.assertNotIn("|| true", job)


if __name__ == "__main__":
    unittest.main()
