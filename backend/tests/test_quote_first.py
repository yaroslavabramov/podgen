"""Proposal verification through the actual journal, acquisition and report handoff."""

import json
from uuid import UUID, uuid4

import pytest

from podgen.domain.errors import Conflict
from podgen.research.hosted.commission import LineResearchRequired, authorized
from podgen.research.hosted.contracts import SEARCH_FIRST, Approval
from podgen.research.hosted.export import export
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.line.engine import advance
from podgen.research.line.reader import RunSourceReader
from podgen.research.materials.resolver import ResearchMaterialResolver
from podgen.runtime.evaluation.journal import EvaluationJournal
from tests.source_acquisition_support import document
from tests.test_line_research import Client, finding, message, reading
from tests.test_research_material_resolver import fixture

A = "https://example.com/new"
B = "https://example.com/alternate"
C = "https://example.com/unknown"
QUOTE = "Ёжик и точные часы."


def reply(*rows, n=1):
    return message(json.dumps(dict(findings=rows, leads=[])), n)


@pytest.fixture
def commission(repo, scope, producer, monkeypatch):
    materials, _, acquire, fetcher = fixture(repo, scope, producer, monkeypatch)
    resolver = ResearchMaterialResolver(
        EvaluationJournal(repo, scope[0]), materials, acquire=acquire, research_backend=SEARCH_FIRST
    )
    run, operation = uuid4(), uuid4()

    def resolve():
        return resolver.resolve(
            "request_research",
            dict(question="What do the clocks show?", reason="Check the hour"),
            run_id=run,
            operation_id=operation,
            guard=lambda: None,
        )

    hand = resolve().result
    child = ResearchJournal(repo, scope[0], UUID(hand["child_run_id"]))
    with child.lock():
        authorized(
            child, lambda h: Approval(request_hash=h, reason="test", accepts_variable_provider_cost=True)
        )
    fetcher.calls.clear()
    return child, RunSourceReader(resolver, resolver.store(run)), fetcher, resolve


def test_only_cited_pages_fetched_and_full_text_bound(commission, tmp_path):
    child, reader, fetcher, resolve = commission
    with child.lock(), pytest.raises(LineResearchRequired):
        authorized(child, hosted_only=True)
    text = "Первая строка. " * 1400 + "Время\nна часах."
    fetcher.documents[B] = document(text, url=B)
    answer = reply(finding("time", B, "Время на часах."), finding("first", B, "Первая строка."))
    answer["output"].insert(
        0,
        dict(
            type="web_search_call",
            status="completed",
            action=dict(type="search", sources=[dict(url=C), dict(url=B)]),
        ),
    )
    client = Client([answer])
    assert advance(child, client, reader)["state"] == "completed"
    assert len(client.bodies) == 1 and [u for u, _ in fetcher.calls] == [B]
    result = child.get("result")["line_research"]
    assert result["version"] == SEARCH_FIRST
    f, g = result["findings"]
    assert f["start"] > 12000 and f["quote"] == text[f["start"] : f["end"]] == "Время\nна часах."
    assert g["source_id"] == f["source_id"]
    resolved = resolve().result
    assert resolved["status"] == "resolved" and len(resolved["reported_source_map"]) == 1
    assert resolved["reported_source_map"][0]["source_id"] == f["source_id"]
    assert export(child, tmp_path / "line")["state"] == "completed"
    assert (tmp_path / "line/turns/line-1-0-check.json").exists()


def test_one_targeted_correction_preserves_accepted_has_no_unread_evidence(commission):
    child, reader, fetcher, _ = commission
    fetcher.documents[B] = document("Всё началось в 1989 году. " * 150, url=B)
    fetcher.documents[C] = TimeoutError()
    client = Client(
        [
            reply(
                finding("good", A, QUOTE),
                finding("bad", B, "Всё началось в 1980 году."),
                finding("empty", C, "unknown"),
            ),
            reply(finding("corrected", B, "Всё началось в 1989 году."), finding("invented", A, "wrong"), n=2),
        ]
    )
    assert advance(child, client, reader)["state"] == "completed"
    assert len(client.bodies) == 2 and [u for u, _ in fetcher.calls] == [A, B, C]
    second = client.bodies[1]
    assert second["previous_response_id"] == "resp_1" and [t["type"] for t in second["tools"]] == [
        "web_search"
    ]
    payload = json.loads(second["input"][0]["content"])
    assert payload["output_language"] == "ru" and len(payload["failed"]) == 2
    mismatch, missing = payload["failed"]
    assert "1989" in mismatch["excerpt"] and len(mismatch["excerpt"]) <= 900
    assert "excerpt" not in missing and missing["reason"] == "source_unavailable"
    result = child.get("result")["line_research"]
    assert [r["title"] for r in result["findings"]] == ["good", "corrected"]
    assert result["rejected"][0]["title"] == "invented"
    assert child.get("line:1:0:check")["accepted"] == 1
    assert child.get("line:1:1:check")["accepted"] == 1


def test_explicit_read_reused_and_failed_publication_does_not_repeat_paid_work(commission, monkeypatch):
    child, reader, fetcher, _ = commission
    client = Client(
        [
            reading([A], 1),
            reply(finding("incorrect", A, "Ёжик и часы."), n=2),
            reply(finding("fixed", A, QUOTE), n=3),
        ]
    )
    original = child.put

    def crash(key, value):
        if key == "result":
            raise RuntimeError("interrupted publication")
        return original(key, value)

    monkeypatch.setattr(child, "put", crash)
    with child.lock(), pytest.raises(Conflict):
        advance(child, client, reader)
    with pytest.raises(RuntimeError, match="interrupted publication"):
        advance(child, client, reader)
    assert child.get("result") is None
    assert len(client.bodies) == 3
    monkeypatch.setattr(child, "put", original)
    resumed = RunSourceReader(reader.resolver, reader.store)
    state = advance(child, client, resumed)
    assert state["state"] == "completed"
    assert len(client.bodies) == 3 and len(fetcher.calls) == 1
    assert child.get("result")["line_research"]["findings"][0]["quote"] == QUOTE
    assert advance(child, client, resumed) == state


def test_failed_correction_resume_reuses_verified_sources_and_accounts_for_attempts(commission):
    from podgen.research.line.errors import Rejected
    from tests.test_line_research import Flaky

    child, reader, fetcher, _ = commission
    failures = [Rejected(429, "unavailable", transient=True)] * 3
    client = Flaky([reply(finding("clock", A, "incorrect"))], [None, *failures])
    state = advance(child, client, reader, sleep=lambda _: None)
    assert state["state"] == "provider_unavailable" and child.get("result") is None
    next_client = Client([reply(finding("fixed", A, QUOTE), n=2)])
    result = advance(child, next_client, RunSourceReader(reader.resolver, reader.store))
    assert result["state"] == "completed"
    assert len(next_client.bodies) == 1 and len(fetcher.calls) == 1
    assert next_client.bodies[0] == client.bodies[1]
    assert child.get("result")["usage"]["rejected_attempts"] == 3


def test_budget_closes_with_accepted_items_without_retrying_an_unknown_correction(commission):
    from podgen.research.line.errors import Unknown
    from tests.test_line_research import Flaky

    child, reader, fetcher, _ = commission
    first = reply(finding("valid", A, QUOTE), finding("guess", A, "wrong"))
    first["usage"]["input_tokens"] = 200000
    client = Flaky([first], [None, Unknown("lost")])
    state = advance(child, client, reader, sleep=lambda _: None)
    assert state["state"] == "completed"
    report = child.get("result")
    assert report["usage"]["closed"] == "budget_consumed_by_unanswered_attempts"
    assert report["usage"]["uncertain_attempts"] == 1
    assert [r["title"] for r in report["line_research"]["findings"]] == ["valid"]
    assert len(fetcher.calls) == 1 and len(client.bodies) == 2


def test_over_budget_keeps_only_original_matches_and_no_extra_generation(commission):
    child, reader, fetcher, _ = commission
    first = reply(finding("valid", A, QUOTE), finding("guess", A, "wrong"))
    first["usage"]["input_tokens"] = 400000
    client = Client([first])
    advance(child, client, reader)
    results = child.get("result")["line_research"]
    assert len(client.bodies) == 1 and len(fetcher.calls) == 1
    assert [r["title"] for r in results["findings"]] == ["valid"]
    assert [r["title"] for r in results["rejected"]] == ["guess"]


def test_failed_explicit_read_is_not_fetched_again_at_verification(commission):
    child, reader, fetcher, _ = commission
    fetcher.documents[C] = TimeoutError()
    client = Client([reading([C], 1), reply(finding("guess", C, "unknown"), n=2), reply(n=3)])
    advance(child, client, reader)
    assert [url for url, _ in fetcher.calls] == [C]
    assert child.get("line:1:1:check")["bindings"] == {C: None}
    assert child.get("result")["line_research"]["findings"] == []
