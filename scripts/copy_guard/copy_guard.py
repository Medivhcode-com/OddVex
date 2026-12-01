#!/usr/bin/env python3
"""The copy guard (P0.6, hard rule 2): fail the build on banned phrases in text users see.

    python3 scripts/copy_guard/copy_guard.py                # the repository it lives in
    python3 scripts/copy_guard/copy_guard.py --root <dir>   # another tree (the tests)

Exit 0: clean. Exit 1: a banned phrase in user-facing text, or an exemption in
``allow.json`` that matches nothing. Exit 2: something could not be scanned (a scope is
missing or empty, a file does not parse, Node or TypeScript is not available): a guard
that cannot read the text never passes it.

The banned phrases (BUILD_PROMPT.md, hard rule 2): lock, guaranteed, can't lose,
risk-free, sure thing, win either way.

What is user-facing text, scope by scope (each reason is beside the scope in SCOPES):

* the API's code: every string constant and every literal part of an f-string in
  ``services/api/src/oddvex_api`` (error messages, notification and email texts, the
  assistant's canned answers and every other text the API sends), except docstrings and
  regular-expression patterns;
* the API's published document ``services/api/openapi.json``: every string (route and
  field descriptions, which the clients and the API reference show);
* the web app and the mobile app: every file in ``src`` (not tests). TypeScript and
  JavaScript: JSX text, string literals and template-literal text, except module
  specifiers, literal types, property names without a space, and the values of
  attributes that are identifiers, URLs or class names (see ``ts_strings.mjs``; on a
  component, only ``key``, ``className``, ``style``, ``href``, ``src`` and the test ids
  are skipped, because a component's other props can become visible text). JSON: every
  string. SVG: every text node. CSS: every quoted string (``content:``). Image and font
  files hold no text. Any other kind of file cannot be scanned (exit 2), so a new kind of
  file holding copy is never passed silently. And every string of
  ``apps/mobile/app.json`` (the store listing and permission texts).

Not scanned, with the reason: tests and test helpers (they hold the phrases on purpose to
test filters), ``alembic/`` and ``services/api/scripts/`` (operator text, never shown to a
user), ``packages/types`` (generated from ``openapi.json``, which is scanned), and the
Markdown documents (not product text).

Matching: HTML entities are decoded; the text is put in Unicode compatibility form
(NFKC) one character at a time: full-width and other compatibility letters become plain
letters, punctuation takes its plain form (``…`` -> ``...``), and a symbol written with
letters or digits (``™`` -> ``TM``, a superscript footnote digit, ``½``) becomes a space,
so that ``Lock™`` and ``Guaranteed²`` keep their word boundary; invisible format
characters (zero-width spaces and joiners, the soft hyphen) are dropped (and,
separately, read as a space), curly apostrophes and the Unicode hyphens and dashes are
folded to ``'`` and ``-``, case is folded and whitespace runs become one space; then
each phrase is matched on word boundaries. The words of a multi-word phrase may be
joined by a space or a hyphen with or without spaces (``can't-lose``, ``sure - thing``,
``win-either-way``), and for ``can't lose`` and ``win either way`` also by a comma
(``win, either way``); a full stop, colon or semicolon ends a phrase. A hyphen next to
``lock`` does not hide it (``lock-of-the-day``, ``mega-lock``), nor does a run of dots
(``Tonight...lock``). ``lock`` is not matched in ``block``, ``clock``, ``unlock``,
``locked``, ``locker``, after a single dot (``yarn.lock``, a file or property name), as
a call (``Lock()``), or in the technical senses, each the whole word before it (a
database, row, table, account, sign-in or advisory lock, a lock screen, a lock
timeout: ``row lock`` passes, ``tomorrow lock`` fails). Not seen (documented limits): a
phrase split across two separate strings or a JSX expression, and look-alike letters
from another script (a Cyrillic ``о`` in ``lоck``).
"""

from __future__ import annotations

import argparse
import ast
import functools
import html
import json
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent

#: Between the words of a multi-word phrase: a space, or a hyphen with or without spaces
#: around it (``sure-thing``, ``sure - thing``; dashes are folded to a hyphen first).
_JOIN = r"(?: ?- ?| )"
#: The same, or a comma (``win, either way``, ``can't, lose``). Not for ``sure thing``
#: (``Sure, things change`` is ordinary English) nor ``risk-free`` (``No risk, free to
#: cancel``). A full stop, a colon or a semicolon ends the phrase: ``You win. Either way,
#: ...`` is two sentences.
_COMMA_JOIN = r"(?: ?- ?| |, ?)"

#: Phrase name -> pattern, applied to normalised text (see :func:`normalise`).
PHRASES: dict[str, re.Pattern[str]] = {
    # "lock" as betting slang for a sure winner (also "lock-of-the-day", "mega-lock");
    # not part of another word, not a file or property name (".lock", "yarn.lock": one
    # dot before it; a run of dots, "Tonight...lock", is punctuation and does not hide
    # it), not a call, and not one of the technical senses. Each technical exclusion is
    # a whole word (``\b``): "row lock" is technical, "tomorrow lock" is not.
    "lock": re.compile(
        r"(?:(?<![\w.])|(?<=\.\.))"
        r"(?<!\badvisory )(?<!\bdatabase )(?<!\brow )(?<!\btable )(?<!\bscreen )"
        r"(?<!\bscreen-)(?<!\bsign-in )(?<!\baccount )"
        r"locks?(?![\w(])(?![ -]screen)(?! timeout)"
    ),
    "guaranteed": re.compile(r"\bguaranteed\b"),
    "can't lose": re.compile(rf"\b(?:can't|cant|cannot|can{_JOIN}not){_COMMA_JOIN}lose\b"),
    "risk-free": re.compile(rf"\brisk(?:{_JOIN})?free\b"),
    "sure thing": re.compile(rf"\bsure{_JOIN}things?\b"),
    "win either way": re.compile(rf"\bwin{_COMMA_JOIN}either{_JOIN}way\b"),
}

_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "′": "'"})
_HYPHENS = str.maketrans(
    {
        **{chr(code): "-" for code in range(0x2010, 0x2016)},  # hyphen to horizontal bar
        "−": "-",  # minus sign
        "﹣": "-",  # small hyphen-minus
        "－": "-",  # fullwidth hyphen-minus
        "­": None,  # soft hyphen: invisible, dropped
    }
)
_SPACE = re.compile(r"\s+")


def _has_format_characters(text: str) -> bool:
    return any(unicodedata.category(char) == "Cf" for char in text)


#: Number categories whose compatibility form is the same digit or letter in a plain
#: form (a full-width digit, a Roman numeral). Letters (L*) and marks (M*) are too.
_WORD_NUMBERS = ("Nd", "Nl")


@functools.lru_cache(maxsize=4096)
def _compatibility(char: str) -> str:
    """One character in compatibility form (NFKC), without letting a symbol join a word.

    A letter or digit takes its plain form (``Ｌ`` -> ``L``). Any other character whose
    compatibility form holds a letter or digit is a symbol written with letters (``™`` ->
    ``TM``, ``℠`` -> ``SM``, a superscript or subscript digit, ``½``): it becomes a space,
    so ``Lock™`` and ``Guaranteed²`` keep their word boundary. One exception: a symbol
    that stands for a single letter (a circled ``Ⓛ``) is that letter. Punctuation keeps
    its compatibility form (``…`` -> ``...``, the full-width apostrophe -> ``'``)."""
    folded = unicodedata.normalize("NFKC", char)
    if folded == char:
        return char
    category = unicodedata.category(char)
    if category[0] in "LM" or category in _WORD_NUMBERS:
        return folded
    if len(folded) == 1 and folded.isalpha():
        return folded
    if any(part.isalnum() for part in folded):
        return " "
    return folded


def normalise(text: str, format_characters: str = "") -> str:
    """Entities decoded, compatibility forms folded (NFKC, character by character so that
    a symbol such as ``™`` never joins a word: see :func:`_compatibility`), invisible
    format characters replaced by ``format_characters`` (dropped by default), apostrophes
    and hyphens folded, case folded, whitespace runs to one space. Matching and
    exemptions both work on this form."""
    text = html.unescape(text)
    if not text.isascii():
        text = "".join(_compatibility(char) for char in text)
        text = unicodedata.normalize("NFKC", text)  # combining marks onto their letters
    text = "".join(
        format_characters if unicodedata.category(char) == "Cf" else char for char in text
    )
    text = text.translate(_APOSTROPHES).translate(_HYPHENS)
    return _SPACE.sub(" ", text.casefold()).strip()


def forms(text: str) -> list[str]:
    """The normalised forms a phrase is looked for in: format characters dropped
    (``gu<ZWSP>aranteed``) and, when there are any, also read as a space
    (``sure<ZWSP>thing``)."""
    dropped = normalise(text)
    if not _has_format_characters(text):
        return [dropped]
    spaced = normalise(text, " ")
    return [dropped] if spaced == dropped else [dropped, spaced]


@dataclass(frozen=True)
class Text:
    path: str  # relative to the root, with forward slashes
    line: int
    kind: str
    text: str


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    phrase: str
    excerpt: str  # the normalised string the phrase was found in


class CannotScan(Exception):
    """A scope that cannot be read: the guard exits 2."""


# ------------------------------------------------------------------- the scopes
@dataclass(frozen=True)
class Scope:
    name: str
    root: str
    patterns: tuple[str, ...]
    reason: str


SCOPES: tuple[Scope, ...] = (
    Scope(
        "api-code",
        "services/api/src/oddvex_api",
        ("**/*.py",),
        "Error messages, notification and email texts and the assistant's answers are "
        "string constants in the API's code.",
    ),
    Scope(
        "api-document",
        "services/api",
        ("openapi.json",),
        "Route and field descriptions are published to the clients and the API reference.",
    ),
    Scope("web", "apps/web/src", ("**/*",), "The web app's screens and messages."),
    Scope("mobile", "apps/mobile/src", ("**/*",), "The mobile app's screens and messages."),
    Scope(
        "mobile-config",
        "apps/mobile",
        ("app.json",),
        "The app's name, store texts and permission prompts.",
    ),
)

#: In the app scopes: file suffix -> how it is read. A suffix in neither map cannot be
#: scanned (exit 2): a new kind of file that may hold copy is never passed silently.
CODE_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})
TEXT_SUFFIXES = frozenset({".json", ".svg", ".css"})
#: Files with no text a user reads, with the reason.
NO_TEXT_SUFFIXES: dict[str, str] = {
    suffix: "An image or a font: no text to read."
    for suffix in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".otf")
}

#: Test files hold banned phrases on purpose (to test the runtime filters).
_TEST_FILE = re.compile(r"(\.test\.|\.spec\.|/test/|/tests/|/__tests__/|/e2e/)")


def _files(root: Path, scope: Scope) -> list[Path]:
    base = root / scope.root
    if not base.is_dir():
        raise CannotScan(f"scope {scope.name}: {scope.root} does not exist")
    files = sorted(
        {
            path
            for pattern in scope.patterns
            for path in base.glob(pattern)
            if path.is_file() and not _TEST_FILE.search("/" + path.relative_to(root).as_posix())
        }
    )
    if not files:
        raise CannotScan(f"scope {scope.name}: no files under {scope.root}")
    return files


# ----------------------------------------------------------------- extractors
def _docstrings(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def python_strings(root: Path, path: Path) -> Iterator[Text]:
    """String constants and f-string parts, without docstrings (they reach a user only
    through ``openapi.json``, scanned on its own) and without regular-expression patterns
    (a constant with ``\\b`` in it: the runtime filters must spell what they catch)."""
    relative = path.relative_to(root).as_posix()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError) as error:
        raise CannotScan(f"cannot parse {relative}: {error}") from error
    skip = _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            if "\\b" in node.value:
                continue
            yield Text(relative, node.lineno, "python", node.value)


def _json_strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _json_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _json_strings(item)


def json_strings(root: Path, path: Path) -> Iterator[Text]:
    """Every string of a JSON document, with the line of its first occurrence."""
    relative = path.relative_to(root).as_posix()
    raw = path.read_text(encoding="utf-8")
    try:
        document = json.loads(raw)
    except ValueError as error:
        raise CannotScan(f"cannot parse {relative}: {error}") from error
    for value in _json_strings(document):
        encoded = json.dumps(value)[1:-1]
        offset = raw.find(encoded)
        line = raw.count("\n", 0, offset) + 1 if offset >= 0 else 1
        yield Text(relative, line, "json", value)


def svg_strings(root: Path, path: Path) -> Iterator[Text]:
    """Every text node of an SVG (``<title>``, ``<desc>``, ``<text>``): what a screen
    reader or the picture itself shows."""
    relative = path.relative_to(root).as_posix()
    try:
        tree = ElementTree.parse(path)  # noqa: S314 - the repository's own files
    except (ElementTree.ParseError, UnicodeDecodeError) as error:
        raise CannotScan(f"cannot parse {relative}: {error}") from error
    for element in tree.iter():
        for value in (element.text, element.tail):
            if value and value.strip():
                yield Text(relative, 1, "svg", value)


_CSS_STRING = re.compile(r"\"((?:[^\"\\\n]|\\.)*)\"|'((?:[^'\\\n]|\\.)*)'")


def css_strings(root: Path, path: Path) -> Iterator[Text]:
    """Every quoted string of a stylesheet (``content: "..."`` is shown on the page)."""
    relative = path.relative_to(root).as_posix()
    raw = path.read_text(encoding="utf-8")
    for match in _CSS_STRING.finditer(raw):
        value = match.group(1) if match.group(1) is not None else match.group(2)
        yield Text(relative, raw.count("\n", 0, match.start()) + 1, "css", value)


def typescript_strings(root: Path, paths: list[Path]) -> Iterator[Text]:
    """JSX text, strings and template text of TypeScript files, read by ``ts_strings.mjs``
    with the TypeScript compiler the web app installs."""
    node = shutil.which("node")
    if node is None:
        raise CannotScan("node is not installed: the web and mobile code cannot be read")
    typescript = HERE.parents[1] / "apps" / "web" / "package.json"
    result = subprocess.run(
        [node, str(HERE / "ts_strings.mjs"), str(typescript)],
        input="\n".join(str(path) for path in paths),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise CannotScan(result.stderr.strip() or "ts_strings.mjs failed")
    for line in result.stdout.splitlines():
        item = json.loads(line)
        yield Text(
            Path(item["file"]).relative_to(root).as_posix(), item["line"], item["kind"], item["text"]
        )


def collect(root: Path) -> list[Text]:
    texts: list[Text] = []
    for scope in SCOPES:
        files = _files(root, scope)
        if scope.name == "api-code":
            for path in files:
                texts.extend(python_strings(root, path))
        elif scope.name in ("web", "mobile"):
            code: list[Path] = []
            for path in files:
                suffix = path.suffix.lower()
                if suffix in CODE_SUFFIXES:
                    code.append(path)
                elif suffix == ".json":
                    texts.extend(json_strings(root, path))
                elif suffix == ".svg":
                    texts.extend(svg_strings(root, path))
                elif suffix == ".css":
                    texts.extend(css_strings(root, path))
                elif suffix not in NO_TEXT_SUFFIXES:
                    relative = path.relative_to(root).as_posix()
                    raise CannotScan(
                        f"{relative}: the guard does not know how to read a {suffix or 'suffix-less'} "
                        "file; teach it (copy_guard.py, CODE_SUFFIXES or TEXT_SUFFIXES) or list "
                        "the suffix in NO_TEXT_SUFFIXES with the reason"
                    )
            if not code:
                raise CannotScan(f"scope {scope.name}: no code files under {scope.root}")
            texts.extend(typescript_strings(root, code))
        else:
            for path in files:
                texts.extend(json_strings(root, path))
    return texts


# --------------------------------------------------------------------- matching
@dataclass(frozen=True)
class Exemption:
    path: str
    phrase: str
    excerpt: str
    reason: str

    def covers(self, hit: Hit, span: tuple[int, int]) -> bool:
        """The hit is in this file, is this phrase, and lies inside this excerpt."""
        if hit.path != self.path or hit.phrase != self.phrase:
            return False
        wanted = normalise(self.excerpt)
        start = hit.excerpt.find(wanted)
        while start >= 0:
            if start <= span[0] and span[1] <= start + len(wanted):
                return True
            start = hit.excerpt.find(wanted, start + 1)
        return False


def load_exemptions(path: Path) -> list[Exemption]:
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        exemptions = [Exemption(**item) for item in items]
    except (ValueError, TypeError) as error:
        raise CannotScan(f"cannot read {path.name}: {error}") from error
    for item in exemptions:
        if item.phrase not in PHRASES or not item.reason.strip() or not item.excerpt.strip():
            raise CannotScan(f"{path.name}: every exemption needs a known phrase, an excerpt and a reason")
    return exemptions


def scan(texts: list[Text], exemptions: list[Exemption]) -> tuple[list[Hit], list[Exemption]]:
    """Hits that no exemption covers, and exemptions that covered nothing."""
    hits: list[Hit] = []
    used: set[int] = set()
    for text in texts:
        for phrase, pattern in PHRASES.items():
            for folded in forms(text.text):
                found = False
                for match in pattern.finditer(folded):
                    found = True
                    hit = Hit(text.path, text.line, phrase, folded)
                    covering = [
                        i for i, e in enumerate(exemptions) if e.covers(hit, match.span())
                    ]
                    if covering:
                        used.update(covering)
                    else:
                        hits.append(hit)
                if found:
                    break  # one form is enough: the same phrase is not reported twice
    unused = [e for i, e in enumerate(exemptions) if i not in used]
    return hits, unused


def _short(text: str, limit: int = 160) -> str:
    return text if len(text) <= limit else f"{text[: limit - 3]}..."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=HERE.parents[1])
    parser.add_argument("--allow", type=Path, default=None, help="default: <root>/scripts/copy_guard/allow.json")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    allow = args.allow or root / "scripts" / "copy_guard" / "allow.json"
    try:
        exemptions = load_exemptions(allow)
        texts = collect(root)
    except CannotScan as error:
        print(f"copy guard: cannot scan: {error}", file=sys.stderr)
        return 2
    hits, unused = scan(texts, exemptions)
    for hit in hits:
        print(f'{hit.path}:{hit.line}: "{hit.phrase}" in "{_short(hit.excerpt)}"')
    for item in unused:
        print(f'{allow.name}: exemption matches nothing: {item.path} "{item.phrase}" in "{item.excerpt}"')
    if hits or unused:
        print(
            f"copy guard: {len(hits)} banned phrase(s), {len(unused)} unused exemption(s). "
            "Reword the text (BUILD_PROMPT.md, hard rule 2).",
            file=sys.stderr,
        )
        return 1
    print(f"copy guard: {len(texts)} strings checked, {len(exemptions)} exemption(s) used, no banned phrase.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
