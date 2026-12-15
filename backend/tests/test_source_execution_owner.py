"""Prepared source ownership and inference/metadata lifetime boundaries."""

from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied
from podgen.retrieval.config import streaming_profile
from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex
from podgen.writing.source_tools import SourceCorpus
from tests.source_search_support import TinyModels
from tests.support.frozen_source_tools import materials
from tests.support.research_navigation_contract import research_materials as research_materials
from tests.support.source_search_index import admitted


def test_execution_source_views_keep_identity_and_fresh_authorization(research_materials):
    run = uuid4()
    calls = []
    allowed = True

    def public():
        pytest.fail("execution locator returned to the generic material graph")

    def authorize(current, *, action=False):
        calls.append((current, action))
        if not allowed:
            raise AccessDenied()

    original = replace(research_materials, authorize=public)
    bound = original.for_execution(SimpleNamespace(sets={run: {}}, authorize_inputs=authorize), run)
    assert bound.as_payload() == original.as_payload()
    assert bound.runtime_admissions is original.runtime_admissions
    corpus = SourceCorpus(bound)
    key, doc = next(iter(corpus.documents.items()))
    locator = f"{key}:{doc.digest}:0:10"
    assert corpus.locate(locator)["text"] == doc.text[:10]
    allowed = False
    with pytest.raises(AccessDenied):
        corpus.locate(locator)
    assert calls == [(run, True), (run, True)]


def test_indexed_search_does_not_hold_a_source_snapshot_during_inference(repo, scope, producer, monkeypatch):
    import io

    from podgen.persistence.text_source import verified_text

    data = materials("Original evidence about bacteria. " * 40)
    text = data.documents[0].text
    blob = repo.save_blob(scope[0], io.BytesIO(text.encode()), "text/plain")
    owner = repo.create(
        scope[0],
        "Policy",
        dict(policy_kind="data", rules=dict(content=blob.model_dump(mode="json"))),
        producer=producer,
        operation_id=uuid4(),
    )
    data.documents[0].text = verified_text(repo, scope[0], owner.ref, blob)
    network = TinyModels()
    monkeypatch.setattr("podgen.retrieval.streaming.models", lambda _: network)
    journal, ref = admitted(repo, scope[0])
    profile = streaming_profile()
    index = StreamingSearchIndex(journal, ref, profile, run_id=uuid4())
    corpus = SourceCorpus(data, retrieval=profile, index=index)
    query, rerank = network.query, network.rerank
    phases = []

    def outside(name, function):
        def checked(*args):
            assert repo._read_authorization.get() is None
            phases.append(name)
            return function(*args)

        return checked

    monkeypatch.setattr(network, "query", outside("query", query))
    monkeypatch.setattr(network, "rerank", outside("rerank", rerank))
    result = corpus.execute(
        "search_sources", dict(query="bacteria", within=None, offset=0, result_version=None), read_id="unused"
    )
    assert "hits" in result, result
    assert result["hits"]
    assert phases == ["query", "rerank"]
