"""A research report is useful context even without a verbatim passage."""

import json
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from podgen.research.export import export
from podgen.research.hosted.contracts import LINE_QUOTATIONS, LINE_SYNTHESIS, Approval
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.line import pinning
from podgen.research.line.commissions import commission
from podgen.research.line.engine import advance
from podgen.research.materials.line_reader import RunSourceReader
from podgen.research.materials.resolver import ResearchMaterialResolver
from podgen.runtime.evaluation.journal import EvaluationJournal
from tests.source_acquisition_support import document
from tests.support.line_research import Client, message, reading
from tests.support.research_material_resolver import fixture
from tests.support.research_navigation_contract import _tools

URL = "https://example.com/new"


def test_commission_is_pinned_separately_from_script_evidence():
    for version in (pinning.OPEN_QUESTIONS, pinning.BOUND_QUESTIONS, pinning.BATCH_READS):
        legacy = commission(version, bound=False)
        assert legacy.profile.version == LINE_QUOTATIONS
        assert '"quote"' in legacy.instructions
    current = commission(pinning.SYNTHESIS, bound=False)
    assert current.profile.version == LINE_SYNTHESIS
    assert current.profile.max_passes == 1 and current.profile.max_turns_per_pass > 1
    assert '"quote"' not in current.instructions
    assert commission(pinning.VERSION, bound=True) == commission(pinning.BATCH_READS, bound=True)


@pytest.fixture
def order(repo, scope, producer, monkeypatch):
    materials, _, acquire, fetcher = fixture(repo, scope, producer, monkeypatch)
    resolver = ResearchMaterialResolver(
        EvaluationJournal(repo, scope[0]), materials, acquire=acquire, research_backend=pinning.SYNTHESIS
    )
    operation, run = uuid4(), uuid4()

    def resolve():
        return resolver.resolve(
            "request_research",
            dict(question="How did the clock work?", reason="Decide whether to include the mechanism."),
            operation_id=operation,
            run_id=run,
            guard=lambda: None,
        )

    child = ResearchJournal(repo, scope[0], UUID(resolve().result["child_run_id"]))
    reader = RunSourceReader(resolver, resolver.store(run))

    def run_model(client):
        return advance(
            child,
            client,
            reader,
            approval_if_missing=lambda h: Approval(
                request_hash=h, reason="fixture", accepts_variable_provider_cost=True
            ),
        )

    return SimpleNamespace(
        run=run_model, resolve=resolve, child=child, fetcher=fetcher, tools=_tools(materials), reader=reader
    )


def test_summary_survives_missing_and_spliced_quotes_and_remains_searchable(order, tmp_path):
    rows = [
        dict(title="Method", what="They measured time.", significance="A working example.", url=URL),
        dict(what="They needed precise clocks.", url=URL, quote="two ... nonadjacent fragments"),
        dict(what="The account corroborates the date.", url="https://example.com/article"),
    ]
    answer = json.dumps(dict(findings=rows, leads=[]))
    client = Client([reading([URL], 1), message(answer, 2)])
    assert order.run(client)["state"] == "completed"
    delivered = order.resolve()
    assert delivered.result["status"] == "resolved"
    assert len(client.bodies) == 2
    assert [u for u, _ in order.fetcher.calls] == ["https://example.com/article", URL]
    assert [r["source_id"] for r in delivered.result["reported_source_map"]] == ["S12", "S11"]
    for admission in delivered.admissions:
        order.tools.corpus.admit(admission)
    page = order.tools.execute("read_research_result", dict(result_id="X1", start=0, end=None), read_id="E1")
    assert page["kind"] == "research_synthesis_not_source_evidence"
    text = page["material_passage"]["text"]
    assert all(row["what"] in text and row["url"] in text for row in rows)
    assert "nonadjacent" not in text and "Source S12" in text
    hits = order.tools.execute(
        "search_sources", dict(query="точные часы", within="S12", offset=0), read_id="E2"
    )
    assert hits["hits"][0]["source_id"] == "S12"
    assert order.run(Client([]))["state"] == "completed"
    assert order.resolve().result == delivered.result
    assert len(order.fetcher.calls) == 2
    export(order.child, tmp_path / "archive")
    assert (tmp_path / "archive/report.md").read_text() == text
    assert (tmp_path / "archive/turns/line-1-1-response.json").exists()


@pytest.mark.parametrize(
    "answer,reason",
    [
        ("invalid", "invalid_research_response"),
        ('{"findings":[]}', "no_findings"),
        ('{"findings":[{"what":"No source","url":"invalid"}]}', "invalid_research_response"),
        ('{"findings":[],"leads":[{"description":"The missing register"}]}', "open_leads_only"),
    ],
)
def test_no_answer_does_not_publish_a_resolved_or_title_only_report(order, answer, reason):
    order.run(Client([message(answer, 1)]))
    delivered = order.resolve()
    assert delivered.result["status"] == "unresolved" and delivered.result["reason"] == reason
    if reason == "open_leads_only":
        assert delivered.result["report_id"] == "X1"
        assert "The missing register" in str(delivered.admissions[0].text)
    else:
        assert "report_id" not in delivered.result and not delivered.admissions
    assert order.resolve().result == delivered.result
    assert order.run(Client([]))["state"] == "completed"


def test_link_only_response_resumes_after_interruption_without_repeating_the_model(order, monkeypatch):
    rows = [dict(what="The times agree.", url=URL), dict(what="Other witnesses.", url=URL + "#other")]
    with monkeypatch.context() as patch:

        def fail(urls):
            assert urls == [URL]
            raise OSError("interrupted before acquisition")

        patch.setattr(order.reader, "retain_links", fail)
        with pytest.raises(OSError):
            order.run(Client([message(json.dumps(dict(findings=rows)), 1)]))
    assert order.child.get("result") is None
    assert order.run(Client([]))["state"] == "completed"
    delivered = order.resolve()
    assert len(order.fetcher.calls) == 2
    assert [r["source_id"] for r in delivered.result["reported_source_map"]] == ["S12", "S12"]


def test_unavailable_original_is_labelled_and_not_downloaded_twice(order):
    order.fetcher.documents[URL] = document("Not found", url=URL, status=404)
    answer = json.dumps(dict(findings=[dict(what="The reported date.", url=URL)]))
    order.run(Client([reading([URL], 1), message(answer, 2)]))
    delivery = order.resolve()
    assert len(order.fetcher.calls) == 2
    assert delivery.result["reported_source_map"] == [
        dict(reported_url=URL, report_numbers=[], source_id=None, availability="unavailable")
    ]
    assert "The reported date." in str(delivery.admissions[0].text)
    assert "document unavailable" in str(delivery.admissions[0].text)


def test_concurrent_resume_cannot_submit_a_second_request(order):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from podgen.domain.errors import Conflict

    started, release = Event(), Event()

    class WaitingClient:
        def create(self, body):
            started.set()
            assert release.wait(timeout=10)
            return message('{"findings":[],"leads":[]}', 1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(order.run, WaitingClient())
        try:
            assert started.wait(timeout=10)
            with pytest.raises(Conflict, match="hosted_research_run_busy"):
                order.run(Client([]))
        finally:
            release.set()
        assert first.result()["state"] == "completed"
    assert order.run(Client([]))["state"] == "completed"
    assert order.resolve().result["status"] == "unresolved"
