"""F07: ``POST /v1/explain`` explains only provenance this API issued, unchanged.

The tag (``provenance/tag.py``) is checked after the JavaScript round trip a client makes;
any change to the inputs, the time, a call, a field, the carrier name or the data mode is
refused with 422 ``unverified_provenance``, even when the posted figure is the one the
changed record would give."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.api.quant_routes import NoVigRequest, quant_no_vig
from oddvex_api.dollar_view.view import DOLLARS_OFF
from oddvex_api.provenance import tag as provenance_tag
from oddvex_api.provenance.collector import Collector
from oddvex_api.provenance.replay import calls_with_arguments, extract

from .explain_support import explain_on, js

NOW = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
ODDS = {"odds": [-110, -105, 400]}


@pytest.fixture
def issued(client: TestClient) -> dict[str, Any]:
    explain_on(client)
    response = client.post("/v1/quant/no-vig", params={"provenance": "true"}, json=ODDS)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _post(client: TestClient, provenance: dict[str, Any], path: str, shown: Any) -> Any:
    return client.post("/v1/explain", json={"provenance": provenance, "path": path, "shown": shown})


def _refused(response: Any) -> None:
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "unverified_provenance"


def test_issued_provenance_is_tagged_and_explains_after_the_round_trip(
    client: TestClient, issued: dict[str, Any]
) -> None:
    provenance = issued["provenance"]
    assert provenance["carrier"] == "NoVigResponse" and len(provenance["tag"]) == 43
    # 100.0 and friends come back as integers from a JavaScript client: still verified.
    answer = _post(client, js(provenance), "hold", js(issued["hold"]))
    assert answer.status_code == 200, answer.text
    assert answer.json()["method"] == "calc.no_vig"


def _rerun(provenance: dict[str, Any], output: str) -> Any:
    """What the changed record gives for ``output``, so the posted figure matches it."""
    return calls_with_arguments(provenance)[0][3][output]


def _changes() -> list[tuple[str, Any]]:
    def odds(p: dict[str, Any]) -> None:
        p["inputs"]["request"]["odds"][2] = 450

    def as_of(p: dict[str, Any]) -> None:
        p["as_of"] = "2026-03-14T19:31:00Z"

    def call(p: dict[str, Any]) -> None:
        p["calls"][0]["args"] = {"market": "moneyline"}

    def field(p: dict[str, Any]) -> None:
        p["fields"]["overround"] = p["fields"]["hold"]

    def carrier(p: dict[str, Any]) -> None:
        p["carrier"] = "ConvertResponse"

    def unknown_carrier(p: dict[str, Any]) -> None:
        p["carrier"] = "NotACarrier"

    def untagged(p: dict[str, Any]) -> None:
        del p["tag"]

    def no_carrier(p: dict[str, Any]) -> None:
        del p["carrier"]

    def other_tag(p: dict[str, Any]) -> None:
        p["tag"] = "A" * 43

    return [
        ("odds", odds),
        ("as_of", as_of),
        ("call", call),
        ("field", field),
        ("carrier", carrier),
        ("unknown_carrier", unknown_carrier),
        ("untagged", untagged),
        ("no_carrier", no_carrier),
        ("other_tag", other_tag),
    ]


@pytest.mark.parametrize(("name", "change"), _changes(), ids=[name for name, _ in _changes()])
def test_a_changed_record_is_refused_even_when_the_figure_reproduces(
    client: TestClient, issued: dict[str, Any], name: str, change: Any
) -> None:
    provenance = copy.deepcopy(issued["provenance"])
    change(provenance)
    shown = _rerun(provenance, "hold") if name == "odds" else issued["hold"]
    if name == "odds":
        assert shown != issued["hold"]
    _refused(_post(client, provenance, "hold", shown))


def test_the_data_mode_is_part_of_the_tag(issued: dict[str, Any]) -> None:
    key = provenance_tag.key_from("test-secret")
    document = issued["provenance"]
    signed = provenance_tag.sign(key, "synthetic", "NoVigResponse", document)
    assert provenance_tag.verify(key, "synthetic", "NoVigResponse", js(document), signed)
    assert not provenance_tag.verify(key, "live", "NoVigResponse", document, signed)
    assert not provenance_tag.verify(
        provenance_tag.key_from("other"), "synthetic", "NoVigResponse", document, signed
    )


def test_a_non_finite_number_never_verifies() -> None:
    key = provenance_tag.key_from("test-secret")
    document = {"as_of": "x", "inputs": {"a": float("nan")}, "calls": [], "fields": {}}
    assert not provenance_tag.verify(key, "synthetic", "NoVigResponse", document, "A" * 43)


def _sealed(**collector: Any) -> Any:
    # F06 gave the route a Dollar View dependency: the off default, as without the parameter.
    return quant_no_vig(NoVigRequest.model_validate(ODDS), Collector(NOW, **collector), DOLLARS_OFF)  # type: ignore[arg-type]


def test_a_collector_without_a_key_tags_nothing() -> None:
    sealed = _sealed()
    assert sealed.provenance.carrier is None and sealed.provenance.tag is None
    assert "carrier" not in sealed.provenance.model_dump(mode="json")


def test_provenance_over_the_explain_limit_is_left_untagged() -> None:
    key = provenance_tag.key_from("test-secret")
    tagged = _sealed(tag_key=key, tag_max=1 << 20, data_mode="synthetic")
    untagged_size = len(_sealed().provenance.model_dump_json())
    assert tagged.provenance.tag is not None
    assert provenance_tag.verify(
        key,
        "synthetic",
        "NoVigResponse",
        tagged.provenance.model_dump(mode="json"),
        tagged.provenance.tag,
    )
    one_under = untagged_size - 1
    over = _sealed(tag_key=key, tag_max=one_under, data_mode="synthetic")
    assert over.provenance.tag is None and over.provenance.carrier is None
    at = _sealed(tag_key=key, tag_max=untagged_size, data_mode="synthetic")
    assert at.provenance.tag is not None


def test_the_figure_explained_is_the_one_at_the_path(issued: dict[str, Any]) -> None:
    """The fixture's figure is the provenance's own value (sanity for the tests above)."""
    assert extract(issued, "hold") == _rerun(issued["provenance"], "hold")


def _nested_body(provenance: dict[str, Any], shown: Any, where: str, depth: int) -> str:
    """The JSON text of an explain request with a list nested ``depth`` deep as an input
    of the record, or as ``shown`` (written as text: the encoder would recurse)."""
    import json

    deep = "[" * depth + "1" + "]" * depth
    body = {"provenance": copy.deepcopy(provenance), "path": "hold", "shown": shown}
    if where == "input":
        body["provenance"]["inputs"]["junk"] = "@deep@"
    else:
        body["shown"] = "@deep@"
    return json.dumps(body).replace('"@deep@"', deep)


def _capture_app_logs(caplog: pytest.LogCaptureFixture) -> None:
    """The application's ``oddvex`` loggers write their own JSON lines and do not
    propagate to the root logger; capture them at info on ``oddvex`` itself."""
    caplog.set_level("INFO")
    caplog.set_level("INFO", logger="oddvex")


@pytest.mark.parametrize("depth", [600, 3000, 9000])
def test_a_deeply_nested_record_is_refused_and_never_a_500(
    client: TestClient,
    issued: dict[str, Any],
    depth: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A posted record that cannot be put in canonical form (here, an input nested too
    deeply to serialise; about 1.2 KB at 600 levels) is an unverified record: 422, logged
    at info, never a 500 with an error traceback. A deep ``shown`` is a mismatch."""
    _capture_app_logs(caplog)
    headers = {"content-type": "application/json"}
    text = _nested_body(issued["provenance"], issued["hold"], "input", depth)
    _refused(client.post("/v1/explain", content=text, headers=headers))
    text = _nested_body(issued["provenance"], issued["hold"], "shown", depth)
    shown = client.post("/v1/explain", content=text, headers=headers)
    assert shown.status_code == 409, shown.text
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")]
    # A malformed record is the caller's, not a fault of this server: info, not warning.
    assert [r for r in caplog.records if r.getMessage() == "explain_unverifiable"]
    assert not [
        r for r in caplog.records if r.name == "oddvex.explain" and r.levelname == "WARNING"
    ]


def test_a_fault_in_the_tag_check_is_refused_and_logged_at_warning(
    client: TestClient,
    issued: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Any other error while checking the tag is a bug of this server, not a bad record:
    the request is still refused (422, never a 500), but the error is logged at warning
    with its traceback, so it does not hide among the info lines of unverified records."""
    from oddvex_api.explain import router

    def broken(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("a bug in the tag code")

    monkeypatch.setattr(router.provenance_tag, "verify", broken)
    _capture_app_logs(caplog)
    _refused(_post(client, issued["provenance"], "hold", issued["hold"]))
    warned = [r for r in caplog.records if r.getMessage() == "explain_tag_check_failed"]
    assert len(warned) == 1 and warned[0].levelname == "WARNING"
    assert warned[0].exc_info is not None and warned[0].exc_info[0] is RuntimeError
    assert not [r for r in caplog.records if r.getMessage() == "explain_unverifiable"]


def _sized_record(size: int) -> dict[str, Any]:
    """An untagged record (no ``carrier``, no ``tag``) whose encoding, as the tagger
    measures it, is ``size`` bytes."""
    from oddvex_api.provenance.schemas import ProvenanceOut

    def encoded(document: dict[str, Any]) -> int:
        model = ProvenanceOut.model_validate(document)
        return len(model.__pydantic_serializer__.to_json(model))

    record: dict[str, Any] = {
        "as_of": "2026-03-14T19:30:00Z",
        "inputs": {"padding": ""},
        "calls": [],
        "fields": {},
    }
    record["inputs"]["padding"] = "x" * (size - encoded(record))
    assert encoded(record) == size
    return record


def test_a_record_left_untagged_for_its_size_is_refused_as_too_large(
    client: TestClient,
) -> None:
    """The API tags no provenance over ``tag.largest_taggable`` (120 KiB). Posting such a
    record back answers 422 ``record_too_large``, whose message does not tell the reader
    to refresh (a refresh cannot make it explainable). A record at the size limit with
    its tag removed is still an unverified record."""
    explain_on(client)
    limit = client.app.state.settings.max_explain_body_bytes  # type: ignore[attr-defined]
    tag_max = provenance_tag.largest_taggable(limit)
    over = _post(client, _sized_record(tag_max + 1), "hold", 0)
    assert over.status_code == 422, over.text[:300]
    error = over.json()["error"]
    assert error["code"] == "record_too_large"
    assert "refresh" not in error["message"].lower()
    _refused(_post(client, _sized_record(tag_max), "hold", 0))


def test_a_deep_shown_on_the_bets_route_is_a_mismatch(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    from .conftest import auth_headers

    explain_on(client)
    caplog.set_level("INFO")
    headers = {**auth_headers(client), "content-type": "application/json"}
    deep = "[" * 3000 + "1" + "]" * 3000
    text = '{"source": "summary", "path": "totals.staked", "shown": ' + deep + "}"
    answer = client.post("/v1/bets/explain", content=text, headers=headers)
    assert answer.status_code == 409, answer.text
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")]


def test_an_untagged_large_provenance_is_encoded_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A provenance too large to tag (the whole-account answers) is encoded once to learn
    its size, and that size is what the budget is charged: never a second encoding."""
    from oddvex_api.provenance.schemas import ProvenanceOut

    original = ProvenanceOut.__pydantic_serializer__
    encodings: list[int] = []

    class Counting:
        def to_json(self, value: Any, *args: Any, **kwargs: Any) -> bytes:
            encodings.append(1)
            return original.to_json(value, *args, **kwargs)

        def __getattr__(self, name: str) -> Any:
            return getattr(original, name)

    key = provenance_tag.key_from("test-secret")
    monkeypatch.setattr(ProvenanceOut, "__pydantic_serializer__", Counting())
    over = _sealed(tag_key=key, tag_max=10, data_mode="synthetic")
    assert over.provenance.tag is None
    assert encodings == [1]
    monkeypatch.undo()
    assert over.provenance._size == len(over.provenance.model_dump_json())


def test_a_tagged_provenance_always_fits_an_explain_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The largest provenance the API tags still leaves room in an explain request for a
    path of the longest allowed length and a plotted chart series as ``shown``: such a
    request is read and checked (422 for this made-up record), never refused with 413."""
    import json

    from oddvex_api.provenance import deps

    seen: list[int | None] = []
    real = deps.Collector

    def capture(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("tag_max"))
        return real(*args, **kwargs)

    monkeypatch.setattr(deps, "Collector", capture)
    explain_on(client)
    assert client.post("/v1/quant/no-vig", params={"provenance": "true"}, json=ODDS).is_success
    limit = client.app.state.settings.max_explain_body_bytes  # type: ignore[attr-defined]
    assert seen == [limit - provenance_tag.BODY_MARGIN]
    tag_max = seen[0]
    assert tag_max is not None
    provenance: dict[str, Any] = {
        "as_of": "2026-03-14T19:30:00Z",
        "inputs": {"padding": ""},
        "calls": [],
        "fields": {},
        "carrier": "LineHistoryOut",
        "tag": "A" * 43,
    }
    base = len(json.dumps(provenance, separators=(",", ":")))
    provenance["inputs"]["padding"] = "x" * (tag_max - base)
    assert len(json.dumps(provenance, separators=(",", ":"))) == tag_max
    series = [{"american": -110, "decimal": 1.909091, "implied_probability": 0.52381}] * 49
    path = "series[1].points[*].price" + ".a" * 137
    body = json.dumps(
        {"provenance": provenance, "path": path, "shown": series}, separators=(",", ":")
    )
    answer = client.post("/v1/explain", content=body, headers={"content-type": "application/json"})
    assert answer.status_code == 422, answer.text[:200]
