"""Exercise reading references across provider turns, including a fresh gateway after interruption."""

import json
from types import SimpleNamespace

import httpx2
import pytest

from podgen.runtime.editorial.attempts import successful_read_passages
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.models import reading_view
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
            other = dict(match, start=position + 2000, end=position + 2006)
            return dict(
                hits=[
                    dict(match, preview="needle", read_start=start, aliases=[match], alias_count=1),
                    dict(other, preview="another hit", aliases=[other, match.copy()], alias_count=2),
                ]
            )
        return frozen.execute(name, args, **options)

    corpus.execute = execute
    search = action(1, "search_sources", query="needle", within="S1")
    turns = []
    receipt = None

    def handler(request):
        nonlocal receipt
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        turns.append(turn)
        results = outputs(body)
        if turn == 0:
            # A parallel read cannot have seen the search response, even if it guessed the ID.
            batch = [search, action(2, ref="F1.1"), action(3, source_id="S1", start=39000, end=None)]
        elif turn == 1:
            hit = results[0]["hits"][0]
            assert set(hit) == {"ref", "source_id", "preview"}
            group = results[0]["hits"][1]
            assert group["alias_count"] == 2
            assert [row["ref"] for row in group["aliases"]] == [group["ref"], hit["ref"]]
            assert results[1]["error"] == "unknown_read_reference"
            assert results[2]["error"] == "invalid_source_tool_arguments"
            return answer(body, turn, [action(4, ref=hit["ref"])], input_tokens=20000)
        elif turn == 2:
            page = results[-1]
            assert set(page) == {"passage", "previous", "next"}
            assert set(page["passage"]) == {"source", "source_id", "read_id", "text"}
            assert "needle" in page["passage"]["text"]
            receipt = page["passage"]["read_id"]
            batch = [
                action(5, "save_working_state", state="Notes", resume_state="Reopen", receipt_ids=[receipt])
            ]
        elif turn == 3:
            assert not results and receipt in json.dumps(body["input"])
            batch = [action(6, ref=receipt), action(7, ref="E6")]
        elif turn == 4:
            assert results[-1]["error"] == "unknown_read_reference"
            page = results[-2]
            assert page["passage"]["text"] == text[start : start + 9600]
            batch = [action(8, ref=page["previous"]), action(9, ref=page["next"])]
        else:
            assert turn == 5
            current, previous, following = [row["passage"]["text"] for row in results if "passage" in row]
            assert previous + current + following == text[start - 9600 : start + 19200]
            batch = [final()]
        return answer(body, turn, batch)

    class Pause(Exception):
        pass

    def guard():
        if any(e["event_kind"] == "source_context_segment" for e in journal.receipts):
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
    assert turns == list(range(6))
    assert corpus.calls == ["search_sources"] + ["read_source"] * 4
    readings = successful_read_passages(journal, journal.root)
    assert [(p["read_id"], p["start"], p["end"]) for p in readings] == [
        ("E4", start, start + 9600),
        ("E6", start, start + 9600),
        ("E8", start - 9600, start),
        ("E9", start + 9600, start + 19200),
    ]


def test_catalog_keeps_usable_links_and_never_changes_the_saved_source():
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/opaque"
    url = "https://museum.example.org/catalog"
    distinct = "https://museum.example.org/original"
    rows = [
        dict(reported_url=redirect, resolved_url=url),
        dict(reported_url=url, resolved_url=url),
        dict(reported_url=distinct, resolved_url=url),
        dict(reported_url=distinct, resolved_url=None, limitations=["Closed"]),
    ]
    visible, _ = reading_view.project("list_sources", dict(sources=rows, next_offset=4), 0, 9600)
    assert visible["next_offset"] == 4
    assert visible["sources"] == [
        dict(resolved_url=url),
        dict(resolved_url=url),
        dict(reported_url=distinct, resolved_url=url),
        dict(reported_url=distinct, limitations=["Closed"]),
    ]
    assert rows[0]["reported_url"] == redirect


def test_report_keeps_context_and_distinct_titles_on_continuation_pages():
    page = dict(read_id="R1", material_id="M1", title="First", text="## First\n\nStory.")
    first = dict(material_passage=page, context=[], next_start=16)
    visible, links = reading_view.project("read_material", first, 0, 9600)
    assert visible["material_passage"]["text"] == page["text"]
    assert "title" not in visible["material_passage"] and "context" not in visible
    assert links[visible["next"]]["start"] == 16
    context = [dict(position="before", text="Story.", report_start=10, report_end=16)]
    second = dict(material_passage=dict(page, read_id="R2", text="More."), context=context)
    visible, _ = reading_view.project("read_material", second, 1, 9600)
    assert visible["material_passage"]["title"] == "First"
    assert visible["context"] == [dict(position="before", text="Story.")]
    assert first["material_passage"]["title"] == "First"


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
            receipt = results[0]["material_passage"]["read_id"]
            batch = [
                action(2, ref=link),
                action(3, "read_research_result", ref=link),
                action(4, "read_material", ref=receipt, context=False),
                action(5, "read_research_result", ref=receipt),
            ]
        else:
            assert turn == 2
            assert results[1]["error"] == "unknown_read_reference"
            assert results[0]["material_passage"]["text"] + results[2]["material_passage"]["text"] == text
            assert "next" not in results[2]
            assert results[3]["error"] == "unknown_read_reference"
            assert results[4]["material_passage"]["text"] == results[0]["material_passage"]["text"]
            batch = [final()]
        return answer(body, turn, batch)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert not successful_read_passages(journal, journal.root)
