"""Real project-local PostgreSQL/pgvector index with explicit cheap inference doubles."""

from types import SimpleNamespace

import numpy as np
import pytest

from podgen.persistence.database import one, query
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import DIVERSE_STREAMING_PROFILE
from podgen.runtime.editorial.search import StreamingSearchIndex
from tests.support.source_search_index import admitted


def test_scope_filters_all_branches_before_ranking_and_fts_handles_language(repo, scope):
    project, _ = scope
    journal, ref = admitted(repo, project)
    index = StreamingSearchIndex(journal, ref, dict(DIVERSE_STREAMING_PROFILE))
    vector = np.zeros((1, 384), dtype=np.float32)
    vector[0, 0] = 1
    for source_id, text, language in (
        ("S1", "Bacteria survived on 25 November 1854. Henry Whitehead.", "en"),
        ("S2", "Бактерии остались живыми. Ноябрь 1854.", "ru"),
        ("S3", "Bacteria survived. Бактерии.", "fr"),
    ):
        doc = SimpleNamespace(text=text, digest=source_id * 32)
        index.add_document(source_id, doc, [(0, len(text))], language, vector)
    for scope_ids in ({"S1"}, {"S2"}, set()):
        branches = index.candidates("Henry Whitehead 1854 бактериями", vector[0], scope_ids, 6)
        assert all(chunk.source_id in scope_ids for branch in branches.values() for chunk, _ in branch)
    assert index.candidates("бактериями", vector[0], {"S2"}, 6)["lexical"]
    assert index.candidates("surviving", vector[0], {"S1"}, 6)["lexical"]
    assert index.candidates("Henry Whitehead", vector[0], {"S1"}, 6)["exact"]
    # All three dictionaries in one scan. The fallback has no stemming.
    for grouped in (False, True):
        matches = index.candidates(
            "surviving бактериями", vector[0], {"S1", "S2", "S3"}, 6, group_exact=grouped
        )
        assert [entry[0].source_id for entry in matches["lexical"]] == ["S1", "S2"]
        assert matches["lexical"][0][1] == matches["lexical"][1][1]


def test_failed_publication_is_atomic_and_project_delete_removes_projection(repo, scope, monkeypatch):
    project, _ = scope
    journal, ref = admitted(repo, project)
    index = StreamingSearchIndex(journal, ref, dict(DIVERSE_STREAMING_PROFILE))
    doc = SimpleNamespace(text="First passage. Second passage.", digest="a" * 64)
    vectors = np.zeros((2, 384), dtype=np.float32)
    vectors[:, 0] = 1
    from sqlalchemy import event
    from sqlalchemy.exc import OperationalError

    def fail(connection, cursor, statement, values, context, many):
        if "INSERT INTO source_search_document_chunks" in statement:
            raise OperationalError("injected", {}, Exception("interrupted write"))

    event.listen(repo.database.engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RetrievalUnavailable):
            index.add_document("S1", doc, [(0, 14), (15, len(doc.text))], "en", vectors)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", fail)
    with repo.database.transaction() as tx:
        row = one(
            tx,
            "SELECT chunk_count,cursor_position,completed FROM source_search_documents WHERE project_id=:p",
            p=project,
        )
        assert not row["completed"] and row["cursor_position"] == row["chunk_count"] == 0
    index.add_document("S1", doc, [(0, 14), (15, len(doc.text))], "en", vectors)
    # Deleting the rebuildable projection cascades its private FTS/vector rows.
    with repo.database.transaction() as tx:
        query(tx, "DELETE FROM source_search_documents WHERE project_id=:p", p=project)
        assert (
            one(tx, "SELECT count(*) AS n FROM source_search_document_chunks WHERE project_id=:p", p=project)[
                "n"
            ]
            == 0
        )
