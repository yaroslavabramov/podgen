"""Real source persistence and line replay with controlled network completions."""

import asyncio
import json
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict
from podgen.research.line import pinning
from podgen.research.line.engine import advance
from podgen.research.materials.line_reader import RunSourceReader
from podgen.research.materials.resolver import ResearchMaterialResolver
from podgen.runtime.editorial.journal import WritingJournal
from podgen.sources.acquisition import service
from tests.source_acquisition_support import ARTICLE, document
from tests.support.line_research import THIRD, Client, make_line, message, reading
from tests.support.research_material_resolver import fixture

URLS = [f"https://example.com/page-{i}" for i in range(5)]


@pytest.fixture
def reader(repo, scope, producer, monkeypatch):
    materials, _, _, _ = fixture(repo, scope, producer, monkeypatch)
    resolver = ResearchMaterialResolver(
        WritingJournal(repo, scope[0]), materials, research_backend=pinning.VERSION
    )
    return RunSourceReader(resolver, resolver.store(uuid4()))


def test_completion_order_does_not_change_source_ids_or_offsets(reader, monkeypatch):
    release = asyncio.Event()
    calls, completed = [], []

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        if url == URLS[2]:
            release.set()
        await asyncio.wait_for(release.wait(), 5)
        if url == URLS[0]:
            await asyncio.sleep(0.01)
        completed.append(url)
        return document(ARTICLE, url=url)

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    requests = [(URLS[0], 0), ("invalid", 0), (URLS[0] + "#fragment", 6), *[(u, 0) for u in URLS[1:]]]
    with reader.store.lock(), pytest.raises(Conflict):
        reader.read_many(requests, 20)
    assert not calls
    result = reader.read_many(requests, 20)
    assert calls == URLS and completed[0] != URLS[0]
    assert [row.get("source_id") for row in result] == ["S12", None, "S12", "S13", "S14", "S15", "S16"]
    assert result[2]["text"] == ARTICLE[6:26]
    assert reader.read_many(requests, 20) == result
    assert calls == URLS


def test_resumed_source_mapping_does_not_materialize_all_old_bodies(reader, monkeypatch):
    from podgen.persistence.text_source import VerifiedText

    async def fetch(self, url, profile, **kwargs):
        return document(ARTICLE, url=url)

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    reader.read_many([(url, 0) for url in URLS], 10)
    resumed = RunSourceReader(reader.resolver, reader.store)
    opened, ensure = [], VerifiedText._ensure

    def count(text):
        opened.append(text.reference)
        return ensure(text)

    monkeypatch.setattr(VerifiedText, "_ensure", count)
    assert resumed.source_for(URLS[0], "S12") == "S12"
    assert not opened
    assert resumed.text("S12") == ARTICLE
    assert len(opened) == 1


def test_url_continuation_is_scoped_to_delivered_pages(reader, repo, scope, monkeypatch):
    text = "before " * 1800 + "last paragraph"
    line = make_line(repo, scope)
    fetched = []

    async def fetch(self, url, profile, **kwargs):
        fetched.append(url)
        return document(text, url=url)

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    client = Client([reading([URLS[0], "U1.1"], 1), reading(["U1.1"], 2), message(THIRD, 3)])
    assert advance(line, client, reader)["state"] == "completed"
    assert fetched == URLS[:1]
    first, invalid = [json.loads(row["output"]) for row in client.bodies[1]["input"]]
    assert invalid["status"] == "invalid_arguments"
    assert first["next"] == "U1.1"
    second = json.loads(client.bodies[2]["input"][0]["output"])
    assert "next" not in second
    assert first["text"] + second["text"] == text
    for page in (first, second):
        assert not {"start", "end", "next_start", "length"} & page.keys()


def test_failed_batch_reuses_paid_answer_and_completed_downloads(reader, repo, scope, monkeypatch):
    line = make_line(repo, scope)
    calls = []
    started = asyncio.Event()

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        if len(calls) == 3:
            started.set()
            raise LookupError("interrupted")
        await asyncio.wait_for(started.wait(), 5)
        return document(url=url)

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    answer = reading(URLS, 1)
    answer["output"].insert(2, dict(type="function_call", call_id="bad", name="read_url", arguments="{"))
    client = Client([answer, message(THIRD, 2)])
    with pytest.raises(LookupError, match="interrupted"):
        advance(line, client, reader)
    assert calls == URLS[:3] and line.get("line:1:0:tools") is None
    assert reader.store.get("material-admission:0") is None
    assert advance(line, client, reader)["state"] == "completed"
    assert len(client.bodies) == 2
    assert calls == URLS[:3] + URLS[2:]
    outputs = line.get("line:1:0:tools")["outputs"]
    assert [o["call_id"] for o in outputs] == ["c10", "bad", "c11", "c12", "c13", "c14"]
    assert outputs[1]["result"]["status"] == "invalid_arguments"
    assert [o["result"].get("source_id") for o in outputs] == ["S12", None, "S13", "S14", "S15", "S16"]


def test_redirect_alias_and_partial_admission_resume_keep_ids(reader, monkeypatch):
    from podgen.research.materials.report_contract import VERSION

    reader.resolver.report_delivery = VERSION
    calls = []

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        resolved = URLS[1] if url == URLS[0] else url
        return document(url=url, resolved=resolved)

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    put = reader.store.put

    def interrupt(key, value):
        if key == "material-admission:1":
            raise RuntimeError("interrupted publication")
        return put(key, value)

    monkeypatch.setattr(reader.store, "put", interrupt)
    requests = [(u, 0) for u in URLS[:3]]
    with pytest.raises(RuntimeError, match="interrupted publication"):
        reader.read_many(requests, 30)
    assert reader.store.get("material-admission:0")["url"] == URLS[0]
    monkeypatch.setattr(reader.store, "put", put)
    assert [r["source_id"] for r in reader.read_many(requests, 30)] == ["S12", "S12", "S13"]
    assert calls == URLS[:3]
