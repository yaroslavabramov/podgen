"""Model-facing search pages over a real PostgreSQL index with offline inference."""

import json
from hashlib import sha256

import httpx2
import pytest

from podgen.domain.errors import AccessDenied, Conflict
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import streaming_profile
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.search import StreamingSearchIndex
from podgen.runtime.models.openai_provider import OpenAIProvider
from podgen.runtime.models.research_tools import ResearchTools
from podgen.runtime.requests.source_tool_contract import bind
from podgen.sources.material_requests import SourceAdmission
from podgen.writing.source_tools import SourceCorpus
from tests.source_search_support import TinyModels
from tests.support.frozen_source_tools import materials
from tests.support.research_runtime import answer, invoke, research_setup
from tests.support.source_search_index import admitted
from tests.support.source_tool_runtime import final


@pytest.mark.parametrize(
    "search,arguments",
    [
        ("search_by_meaning", dict(question="What is known about bacteria?")),
        ("search_keywords", dict(terms="bacteria")),
    ],
)
def test_search_pages_keep_scope_and_reject_unknown_links_after_restart(
    repo, scope, monkeypatch, search, arguments
):
    store, ref = admitted(repo, scope[0])
    monkeypatch.setattr("podgen.retrieval.streaming.models", lambda _: TinyModels())
    index = StreamingSearchIndex(store, ref, streaming_profile())
    packet = materials("Observation without the search term.")
    packet.runtime_admissions = []
    for i in range(2, 14):
        text = f"Retained bacteria measurement {i}."
        packet.runtime_admissions.append(
            SourceAdmission(f"S{i}", "Observation", text, sha256(text.encode()).hexdigest(), ref)
        )
    corpus = SourceCorpus(packet, retrieval=streaming_profile(), index=index)
    journal, profile, limits, _ = research_setup(monkeypatch)
    journal.root["stage"] = "fact-review"
    body = bind(
        journal.request(journal.root), "fact-review", profile, journal.snapshot["source_tool_contract"]
    )
    journal.root["request_record_id"] = journal.store_request(body)

    def call(n, name, **args):
        return dict(
            type="function_call",
            call_id=f"search_{n}",
            name=name,
            status="completed",
            arguments=json.dumps(args),
        )

    turns = []

    def handler(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        turns.append(turn)
        results = [
            json.loads(i["output"][0]["text"])
            for i in body["input"]
            if i.get("type") == "function_call_output"
        ]
        assert not any(
            field in json.dumps(results)
            for field in ("result_version", "next_offset", "aliases_of", "reading_links", "ranking")
        )
        if turn == 0:
            batch = [
                call(1, search, within=None, **arguments),
                call(2, "continue_search", ref="Q1"),
            ]
        elif turn == 1:
            assert results[0]["total_hits"] == (12 if search == "search_keywords" else 13)
            assert results[1]["error"] == "unknown_search_page" and results[1]["next_action"]
            batch = [call(3, "continue_search", ref=results[0]["next_page"])]
        elif turn == 2:
            assert results[2]["hits"]
            assert {hit["source_id"] for hit in results[0]["hits"]}.isdisjoint(
                hit["source_id"] for hit in results[2]["hits"]
            )
            batch = [call(4, "read_source", ref=results[2]["hits"][0]["ref"])]
        else:
            assert turn == 3
            assert results[3]["passage"]["source_id"] == results[2]["hits"][0]["source_id"]
            batch = [final()]
        return answer(body, turn, batch)

    class Pause(Exception):
        pass

    def guard():
        if sum(e["event_kind"] == "source_tool_result" for e in journal.receipts) == 2:
            raise Pause

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:

        def run(**kwargs):
            gateway = ModelGateway(
                journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
            )
            return invoke(gateway, journal.root, profile, limits, **kwargs)

        with pytest.raises(Pause):
            run(guard=guard)
        assert run() == '{"answer":"done"}'
    assert turns == [0, 1, 2, 3]
    records = [
        journal.records[e["record_id"]]["data"]
        for e in journal.receipts
        if e["event_kind"] == "source_tool_result"
    ]
    assert records[0]["name"] == search
    assert json.loads(records[0]["raw_arguments"]) == dict(arguments, within=None)
    assert records[0]["result"]["result_version"] == records[2]["result"]["result_version"]
    assert "search_delivery_identity" not in records[1]
    assert records[2]["search_delivery_identity"]["passages"]


def test_backend_search_failures_are_not_model_argument_errors(monkeypatch):
    journal, _, _, corpus = research_setup(monkeypatch)
    proxy = ResearchTools(journal, journal.root, corpus, None, lambda: None)
    for failure in (
        AccessDenied(),
        RetrievalUnavailable("source_search_index_unavailable"),
        Conflict("source_search_result_binding_changed"),
        Conflict("source_search_result_version_mismatch"),
    ):

        def fail(*a, _failure=failure, **kw):
            raise _failure

        monkeypatch.setattr(corpus, "execute", fail)
        with pytest.raises(type(failure)) as raised:
            proxy.execute("search_sources", dict(query="check", within=None, offset=0), read_id="E4")
        assert raised.value is failure
