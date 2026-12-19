"""Exercise reading references across provider turns, including a fresh gateway after interruption."""

import json
from types import SimpleNamespace

import httpx2
import pytest

from podgen.runtime.editorial.attempts import successful_read_passages
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.models.openai_provider import OpenAIProvider
from podgen.writing.source_tools.corpus import SourceCorpus
from tests.support.frozen_source_tools import materials
from tests.support.research_runtime import answer, invoke, research_setup
from tests.support.source_tool_runtime import call, final


def action(n, name="read_source", **args):
    return dict(call(n), name=name, arguments=json.dumps(args))


def outputs(body):
    return [
        json.loads(item["output"][0]["text"])
        for item in body["input"]
        if item.get("type") == "function_call_output"
    ]


def test_search_then_read_after_restart_with_exact_private_receipts(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    text = "before " * 8000 + "needle" + " after" * 4000
    frozen = SourceCorpus(materials(text))
    position = text.index("needle")
    start = position - 1024

    def execute(name, args, **options):
        corpus.calls.append(name)
        if name == "search_sources":
            match = dict(source_id="S1", start=position, end=position + 6)
            return dict(hits=[dict(match, preview="needle", read_start=start, aliases=[match])])
        return frozen.execute(name, args, **options)

    corpus.execute = execute
    search = action(
        1, "search_sources", query="needle", within="S1", offset=0, aliases_of=None, result_version=None
    )
    turns = []

    def handler(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        turns.append(turn)
        results = outputs(body)
        if turn == 0:
            # A parallel read cannot have seen the search response, even if it guessed the ID.
            batch = [search, action(2, ref="F1.1"), action(3, source_id="S1", start=39000, end=None)]
        elif turn == 1:
            hit = results[0]["hits"][0]
            assert set(hit) == {"ref", "source_id", "preview", "aliases"}
            assert hit["ref"] == hit["aliases"][0]["ref"]
            assert results[1]["error"] == "unknown_read_reference"
            assert results[2]["error"] == "invalid_source_tool_arguments"
            batch = [action(4, ref=hit["ref"])]
        elif turn == 2:
            page = results[-1]
            assert set(page) == {"passage", "previous", "next"}
            assert set(page["passage"]) == {"source", "source_id", "read_id", "text"}
            assert "needle" in page["passage"]["text"]
            batch = [action(5, ref=page["previous"]), action(6, ref=page["next"])]
        else:
            assert turn == 3
            current, previous, following = [row["passage"]["text"] for row in results[-3:]]
            assert previous + current + following == text[start - 9600 : start + 19200]
            batch = [final()]
        return answer(body, turn, batch)

    class Pause(Exception):
        pass

    def guard():
        if sum(e["event_kind"] == "source_tool_result" for e in journal.receipts) == 3:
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
    assert corpus.calls == ["search_sources", "read_source", "read_source", "read_source"]
    readings = successful_read_passages(journal, journal.root)
    assert [(p["read_id"], p["start"], p["end"]) for p in readings] == [
        ("E4", start, start + 9600),
        ("E5", start - 9600, start),
        ("E6", start + 9600, start + 19200),
    ]


def test_supplemental_report_link_cannot_open_source_or_other_report(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    text = "report " * 2000
    corpus.supplemental_reports = dict(X2=SimpleNamespace(title="Report", text=text))
    corpus.admission_catalog = {}

    def handler(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        results = outputs(body)
        if turn == 0:
            batch = [action(1, "read_research_result", ref="X2")]
        elif turn == 1:
            link = results[0]["next"]
            batch = [action(2, ref=link), action(3, "read_research_result", ref=link)]
        else:
            assert turn == 2
            assert results[1]["error"] == "unknown_read_reference"
            assert results[0]["material_passage"]["text"] + results[2]["material_passage"]["text"] == text
            assert "next" not in results[2]
            batch = [final()]
        return answer(body, turn, batch)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert not successful_read_passages(journal, journal.root)
