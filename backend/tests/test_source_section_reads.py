"""Research sections refer to documents without opening every stored text."""

from dataclasses import replace
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.blob_batch import save_blobs
from podgen.persistence.execution import text as text_access
from podgen.persistence.text_source import text_projections, verified_text
from podgen.retrieval.config import streaming_profile
from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex
from podgen.writing.source_tools import SourceCorpus
from tests.authorization_helpers import withdraw_blob
from tests.source_search_support import TinyModels
from tests.support.model_step_publication import setup
from tests.support.research_navigation_contract import research_materials as research_materials
from tests.support.reusable_source_documents import build, retained_document
from tests.support.source_search_index import admitted


@pytest.mark.parametrize("indexed", [False, True])
def test_only_the_requested_section_page_opens_text(
    repo, scope, producer, research_materials, indexed, monkeypatch
):
    project, _ = scope
    report, primary = research_materials.documents
    source = retained_document(repo, project, producer, primary.text)
    options = {}
    if indexed:
        journal, shared = admitted(repo, project)
        run_id = uuid4()
        with text_projections():
            build(journal, shared, {"S11": source}, TinyModels(), run_id=run_id)
        profile = streaming_profile()
        options = dict(
            retrieval=profile,
            index=StreamingSearchIndex(journal, shared, profile, run_id=run_id, reopen=True),
        )

    text = verified_text(repo, project, source.text.reference, source.text.blob)
    materials = replace(
        research_materials, documents=(report, replace(primary, text=text, ref=text.reference))
    )
    reads = []
    original = repo.objects.iter_read

    def observe(owner, blob):
        reads.append(blob)
        return original(owner, blob)

    monkeypatch.setattr(repo.objects, "iter_read", observe)
    with text_projections():
        corpus = SourceCorpus(materials, **options)
        section = next(alias for alias, entries in corpus.cards.items() if entries)

        def browse(offset):
            args = dict(query="", within=section, offset=offset)
            if indexed:
                args["result_version"] = None
            return corpus.execute("search_sources", args, read_id="unused")["hits"]

        assert browse(1) == []
        assert reads == []
        (hit,) = browse(0)
        assert (hit["source_id"], hit["start"], hit["end"]) == ("S11", 0, len(primary.text))
        assert hit["preview"] and primary.text.startswith(hit["preview"])
        assert reads == [text.blob]
        withdraw_blob(repo, project, text.blob)
        with pytest.raises(AccessDenied):
            browse(0)


def test_bound_read_resolves_one_text_but_still_requires_the_entire_input_grant(
    repo, scope, research_materials, monkeypatch
):
    project, _ = scope
    journal, root, *_ = setup(repo, scope)
    run_id = root["run_id"]
    documents = research_materials.documents
    blobs = save_blobs(repo, project, [(d.text.encode(), "text/plain") for d in documents])
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(blobs=[b.model_dump(mode="json") for b in blobs]))
    journal.execution.prepare(run_id, generation=[ref])
    loaded = []
    for doc, blob in zip(documents, blobs, strict=True):
        text = verified_text(repo, project, ref, blob)
        text.bind_execution(journal.execution, run_id)
        loaded.append(replace(doc, ref=ref, text=text))
    corpus = SourceCorpus(replace(research_materials, shared_ref=ref, documents=tuple(loaded)))
    corpus.bind_execution(journal.execution, run_id)

    selected = set()
    original = text_access.authorize_texts

    def track(repo, store, run_id, project, bindings):
        bindings = tuple(bindings)
        selected.update(blob.sha256 for _, blob in bindings)
        return original(repo, store, run_id, project, bindings)

    monkeypatch.setattr(text_access, "authorize_texts", track)
    args = dict(source_id="S11", start=0, end=17)
    result = corpus.execute("read_source", args, read_id="E1")
    assert result["passage"]["text"] == documents[1].text[:17]
    assert selected == {blobs[1].sha256}

    selected.clear()
    result = corpus.execute(
        "read_material", dict(material_id="M1", start=0, end=17, context=True), read_id="E2"
    )
    assert result["material_passage"]["text"] == documents[0].text[:17]
    assert selected == {blobs[0].sha256}

    withdraw_blob(repo, project, blobs[0])
    with pytest.raises(AccessDenied):
        corpus.execute("read_source", args, read_id="E3")
