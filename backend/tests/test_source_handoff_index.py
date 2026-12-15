"""A writing run can reopen bound source labels without replaying archived bodies."""

from contextlib import contextmanager
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import query
from podgen.persistence.text_source import VerifiedText
from podgen.retrieval.config import streaming_profile
from podgen.retrieval.lexical import language
from podgen.retrieval.streaming import StreamingSearch
from podgen.retrieval.streaming_build import pending_documents
from podgen.runtime.evaluation.research_indexing import RunIndexer
from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex
from podgen.sources.material_requests import SourceAdmission
from tests.authorization_helpers import withdraw_blob
from tests.source_search_support import TinyModels
from tests.support.reusable_source_documents import retained_document
from tests.support.source_search_index import admitted

CONTENT = "Retained source text about bacteria, with Unicode déjà vu. " * 20


def forbidden(*args):
    pytest.fail("a previously bound source body was reopened")


@contextmanager
def capture(repo):
    calls = []

    def observe(conn, cursor, sql, params, context, many):
        calls.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        yield calls
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)


def test_background_and_writing_handoffs_authorize_one_batch_of_owners(repo, scope, producer, monkeypatch):
    project = scope[0]
    journal, shared = admitted(repo, project)
    profile, run, network = streaming_profile(), uuid4(), TinyModels()
    owners = [retained_document(repo, project, producer, CONTENT) for _ in range(8)]
    assert len({item.text.reference for item in owners}) == len(owners)
    docs = {f"S{i + 1}": owners[i % len(owners)] for i in range(32)}
    fresh = StreamingSearchIndex(journal, shared, profile, run_id=run)
    with capture(repo) as calls:
        pending = pending_documents(fresh, list(docs.items()))
    assert len(pending) == len(docs)
    assert sum("AS access_graph" in sql for sql in calls) == 1

    first = StreamingSearch({"S1": docs["S1"]}, {}, profile, index=fresh, network=network)
    key = first.index.document_keys["S1"]
    assert fresh.prepare_documents([(name, doc, language(CONTENT)) for name, doc in docs.items()]) == set(
        docs
    )
    index = StreamingSearchIndex(journal, shared, profile, run_id=run, reopen=True)
    reader = RunIndexer(index, profile, network)
    for name, doc in docs.items():
        reader.add(SourceAdmission(name, doc.title, doc.text, doc.digest, doc.text.reference))
    monkeypatch.setattr(VerifiedText, "_ensure", forbidden)
    with capture(repo) as calls:
        reader.drain()
    assert sum("source_search_memberships" in sql for sql in calls) == 1
    assert sum("AS access_graph" in sql for sql in calls) == 1
    assert not reader.diagnostics and reader.index.document_keys == dict.fromkeys(docs, key)
    writing = StreamingSearchIndex(journal, shared, profile, run_id=run, reopen=True)
    assert (
        StreamingSearch(docs, {}, profile, index=writing, network=network).index.document_keys
        == reader.index.document_keys
    )


def test_reopening_rebuilds_missing_data_but_rejects_changed_or_withdrawn_inputs(
    repo, scope, producer, monkeypatch
):
    project = scope[0]
    journal, shared = admitted(repo, project)
    profile, run, network = streaming_profile(), uuid4(), TinyModels()
    doc = retained_document(repo, project, producer, CONTENT)

    def reopen():
        index = StreamingSearchIndex(journal, shared, profile, run_id=run, reopen=True)
        return StreamingSearch({"S1": doc}, {}, profile, index=index, network=network).index.document_keys

    keys = reopen()
    emitted = network.embedded
    assert emitted > 0
    with repo.database.transaction() as tx:
        query(tx, "DELETE FROM source_search_memberships WHERE project_id=:p", p=project)
    assert reopen() == keys
    assert network.embedded == emitted
    with repo.database.transaction() as tx:
        query(tx, "DELETE FROM source_search_documents WHERE project_id=:p", p=project)
    assert reopen() == keys
    assert network.embedded == emitted * 2
    with repo.database.transaction() as tx:
        query(tx, "UPDATE source_search_documents SET language='stale' WHERE project_id=:p", p=project)
    with pytest.raises(Conflict, match="document_binding_changed"):
        reopen()
    withdraw_blob(repo, project, doc.text.blob)
    monkeypatch.setattr(VerifiedText, "_ensure", forbidden)
    with pytest.raises(AccessDenied):
        reopen()
