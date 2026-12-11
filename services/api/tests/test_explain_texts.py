"""F07: every registered output has its reviewed text, every input a presenter, every
argument a label, and an explanation shows the text of the version its call records."""

from __future__ import annotations

import inspect
import re
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from oddvex_api.explain import build as explain_build
from oddvex_api.explain import presenters, texts, why
from oddvex_api.provenance import registry
from oddvex_api.provenance.registry import Method
from oddvex_api.provenance.schemas import ProvenanceOut

_SENTENCE = re.compile(r"^[A-Z0-9].*\.$", re.DOTALL)


def _wording(where: str, text: str) -> list[str]:
    problems = []
    if not text.strip():
        problems.append(f"{where}: empty")
    if len(text) > 160:
        problems.append(f"{where}: {len(text)} characters")
    if not _SENTENCE.match(text):
        problems.append(f"{where}: not a sentence ending with a full stop")
    if "!" in text:
        problems.append(f"{where}: exclamation mark")
    return problems


def test_every_registered_output_has_exactly_its_text() -> None:
    problems = []
    for key, method in registry.REGISTRY.items():
        written = texts.OUTPUTS.get(key)
        if written is None:
            problems.append(f"{method.ref}: no texts")
            continue
        if set(written) != set(method.outputs):
            problems.append(
                f"{method.ref}: missing {sorted(set(method.outputs) - set(written))}, "
                f"stale {sorted(set(written) - set(method.outputs))}"
            )
    problems += [
        f"{m}@{v}: texts for a version that is not registered"
        for m, v in texts.OUTPUTS
        if (m, v) not in registry.REGISTRY
    ]
    assert problems == []


def test_texts_follow_the_wording_rules() -> None:
    problems = []
    every = [
        (f"{m}@{v} {output}", text)
        for (m, v), outputs in texts.OUTPUTS.items()
        for output, text in outputs.items()
    ] + [(f"marker {name}", text) for name, text in texts.MARKERS.items()]
    for where, text in every:
        if not text.name.strip() or text.name != text.name.strip():
            problems.append(f"{where}: name")
        if len(text.summary) != 2:
            problems.append(f"{where}: two lines expected")
        for index, line in enumerate(text.summary):
            problems += _wording(f"{where} line {index + 1}", line)
        if not text.formula.strip() or not text.formula.endswith("."):
            problems.append(f"{where}: formula")
    assert problems == []


def test_hit_rate_texts_never_call_a_past_rate_a_chance() -> None:
    """Constitution 2.4: a historical hit rate is never a probability of a future outcome."""
    for key in (("prop.hit_rate", 1), ("prop.board_hit_rate", 1)):
        rate = texts.OUTPUTS[key]["rate"]
        assert "not the chance" in " ".join(rate.summary)


def test_every_input_has_a_presenter_and_one_market_classification() -> None:
    names = {name for method in registry.REGISTRY.values() for name in method.inputs}
    assert names <= set(presenters.INPUTS), sorted(names - set(presenters.INPUTS))
    assert names <= presenters.MARKET_INPUTS | presenters.OTHER_INPUTS
    assert not presenters.MARKET_INPUTS & presenters.OTHER_INPUTS
    assert set(presenters.INPUTS) == presenters.MARKET_INPUTS | presenters.OTHER_INPUTS


def test_every_argument_has_a_label() -> None:
    arguments = {
        name
        for method in registry.REGISTRY.values()
        for name in inspect.signature(method.fn).parameters
        if name not in method.inputs
    }
    assert arguments <= set(presenters.ARG_LABELS), sorted(arguments - set(presenters.ARG_LABELS))


def test_why_rules_follow_the_wording_rules() -> None:
    problems = []
    for key, rule in why.RULES.items():
        if len(rule.summary) != 2:
            problems.append(f"{key}: two lines expected")
        for index, line in enumerate(rule.summary):
            if not _SENTENCE.match(line) or "!" in line or len(line) > 200:
                problems.append(f"{key} line {index + 1}")
    assert problems == []


# ------------------------------------------------------------ version lookup
def _hold_v2(quotes: list[object]) -> dict[str, object]:
    out = registry.run("odds.hold", 1, quotes=quotes)
    return out


@pytest.fixture
def hold_v2() -> Iterator[None]:
    """A test-only ``odds.hold`` version 2 with its own text."""
    v1 = registry.get("odds.hold", 1)
    method = Method("odds.hold", 2, _hold_v2, v1.inputs, v1.outputs, "Test only.", v1.sample)
    registry.REGISTRY[("odds.hold", 2)] = method
    registry.CURRENT["odds.hold"] = 2
    texts.OUTPUTS[("odds.hold", 2)] = {
        "book_keys": texts.OUTPUTS[("odds.hold", 1)]["book_keys"],
        "holds": texts.Text("Hold, second version", ("First line.", "Second line."), "Test."),
    }
    try:
        yield
    finally:
        del registry.REGISTRY[("odds.hold", 2)]
        registry.CURRENT["odds.hold"] = 1
        del texts.OUTPUTS[("odds.hold", 2)]


def _hold_provenance(version: int) -> ProvenanceOut:
    quotes = [
        ["northline", "open", "2026-03-14T19:28:10Z", [["home", None, -120], ["away", None, 100]]],
        ["cardinal", "open", "2026-03-14T19:29:58Z", [["home", None, -121], ["away", None, 100]]],
    ]
    return ProvenanceOut(
        as_of=datetime(2026, 3, 14, 19, 30, tzinfo=UTC),
        inputs={"quotes": quotes},
        calls=[{"method": "odds.hold", "version": version, "inputs": ["quotes"]}],  # type: ignore[list-item]
        fields={
            "holds[*].hold": {"call": 0, "output": "holds"},  # type: ignore[dict-item]
            "holds[*].sportsbook_key": {"call": 0, "output": "book_keys"},  # type: ignore[dict-item]
        },
    )


def test_an_explanation_shows_the_text_of_the_recorded_version(hold_v2: None) -> None:
    from oddvex_api.api.schemas import EventOddsOut

    shown = registry.run("odds.hold", 1, quotes=_hold_provenance(1).inputs["quotes"])["holds"][1]
    answers = {
        version: explain_build.build(
            _hold_provenance(version),
            EventOddsOut,
            "holds[1].hold",
            shown,
            book_names={},
            data_mode="synthetic",
        )
        for version in (1, 2)
    }
    assert answers[1].version == 1 and answers[1].name == "Hold"
    assert answers[2].version == 2 and answers[2].name == "Hold, second version"
