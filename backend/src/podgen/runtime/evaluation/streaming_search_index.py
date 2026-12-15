"""Run-local search authority over reusable, atomically published document projections."""

import json
from contextlib import contextmanager

from sqlalchemy.exc import SQLAlchemyError

from podgen.domain.errors import Conflict
from podgen.persistence.database import one, query
from podgen.retrieval import RetrievalUnavailable

from .document_projection import DocumentProjection, encode_chunks, identity
from .legacy_source_index import adopt as adopt_legacy
from .source_search_index import WHERE, PostgresSearchIndex
from .source_search_membership import bind, register_dependencies


class StreamingSearchIndex(PostgresSearchIndex):
    passage_table = "source_search_document_chunks"

    def __init__(self, journal, shared_input_ref, profile, *, run_id, reopen=False):
        from uuid import uuid5

        scope = journal.record(
            dict(
                contract="run-source-search-scope/1",
                run_id=str(run_id),
                shared_input_ref=shared_input_ref.model_dump(mode="json"),
            ),
            record_id=uuid5(run_id, "source-search-scope/1"),
        )
        super().__init__(journal, scope, profile)
        self.projections = DocumentProjection(self)
        self.registered_dependencies = set()
        self.document_keys = {}
        self.reopen = reopen

    @contextmanager
    def transaction(self):
        try:
            with self.access.transaction() as current:
                yield current
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    @contextmanager
    def document(self, source_id, doc, language):
        key = identity(doc, self.profile, language)
        try:
            with self.projections.lock(key):
                yield self.begin_document(source_id, doc, language)
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    def begin_document(self, source_id, doc, language):
        self.access.source_hashes.add(doc.digest)
        key = identity(doc, self.profile, language)
        with self.transaction() as (tx, hashes):
            state = self._begin(tx, source_id, key, doc, language, hashes)
        # Cache registration only after commit; a failed transaction must retry it.
        self.registered_dependencies.update(hashes)
        self.document_keys[source_id] = key
        return state

    def _begin(self, tx, source_id, key, doc, language, hashes):
        state = self.projections.begin(tx, key, doc, language)
        register_dependencies(self, tx, hashes)
        bind(self, tx, {source_id: key})
        if state["cursor_position"] == 0 and not state["completed"]:
            imported = adopt_legacy(self, tx, source_id, key, doc, language)
            if imported is not None:
                state = imported
        return state

    def restore_documents(self, documents):
        """Skip old language samples only for content-bound sources in this run."""
        from podgen.persistence.source_reading import read_sources
        from podgen.persistence.text_source import VerifiedText

        if len(documents) > 64:
            raise Conflict("source_search_prepare_batch_too_large")
        sources = {
            name: doc
            for name, doc in documents
            if (self.reopen or name in self.document_keys)
            and isinstance(doc.text, VerifiedText)
            and doc.text.sha256 == doc.text.blob.sha256 == doc.digest
        }
        if not sources:
            return set()
        identities = {name: doc.digest for name, doc in sources.items()}
        self.access.source_hashes.update(identities.values())
        with self.transaction() as (tx, hashes):
            with read_sources(sources.values(), prefetch_all=True):
                for doc in sources.values():
                    doc.text.authorize()
            ready = self.projections.restored(tx, identities)
            register_dependencies(self, tx, hashes)
        self.registered_dependencies.update(hashes)
        self.document_keys.update(ready)
        return set(ready)

    def prepare_documents(self, documents):
        """Bind one bounded metadata batch, reusing completed work before inference."""
        if len(documents) > 64:
            raise Conflict("source_search_prepare_batch_too_large")
        self.access.source_hashes.update(doc.digest for _, doc, _ in documents)
        keys, unique = {}, {}
        for source_id, doc, language in documents:
            key = identity(doc, self.profile, language)
            if keys.setdefault(source_id, key) != key:
                raise Conflict("source_search_document_binding_changed")
            unique[key] = doc, language
        with self.transaction() as (tx, hashes):
            completed = self.projections.prepared(tx, unique)
            ready = {source: key for source, key in keys.items() if key in completed}
            register_dependencies(self, tx, hashes)
            bind(self, tx, ready, expected=keys)
        self.registered_dependencies.update(hashes)
        self.document_keys.update(ready)
        return set(ready)

    def refresh_dependencies(self):
        """Bind fresh provenance even when document/ranking identity is unchanged."""
        with self.transaction() as (tx, hashes):
            register_dependencies(self, tx, hashes)
        self.registered_dependencies.update(hashes)

    def append_batch(self, source_id, doc, ranges, language, vectors, *, previous, cursor, texts=None):
        key = identity(doc, self.profile, language)
        if self.document_keys.get(source_id) != key:
            raise Conflict("source_search_document_binding_changed")
        if not previous < cursor <= len(doc.text):
            raise Conflict("source_search_build_cursor_invalid")
        if texts is None:
            from podgen.persistence.source_reading import read_sources

            with read_sources([doc]):
                texts = [doc.text[start:end] for start, end in ranges]
        chunks = encode_chunks(ranges, vectors, texts, cursor)
        with self.transaction() as (tx, _):
            self.projections.append(tx, key, language, chunks, previous=previous, cursor=cursor)

    def finish_empty(self, source_id):
        with self.transaction() as (tx, _):
            self.projections.finish_empty(tx, self.document_keys[source_id])

    def permitted(self):
        # Exhaustive branches operate over this run's labels and completed data.
        # Shared vectors never imply that another run may search a document.
        return (
            "WITH permitted AS NOT MATERIALIZED (SELECT m.source_id,c.start_offset,c.end_offset,c.language,c.lexical,c.exact_terms,c.phrase_text,c.embedding,c.passage_sha256 "
            "FROM source_search_memberships m JOIN source_search_documents d ON d.project_id=m.project_id AND d.document_key=m.document_key "
            "JOIN source_search_document_chunks c ON c.project_id=d.project_id AND c.document_key=d.document_key WHERE "
            + " AND ".join("m." + part for part in WHERE.split(" AND "))
            + " AND m.source_id=ANY(:scope) AND d.completed) "
        )

    def result(self, key, request, rows=None):
        with self.transaction() as (tx, _):
            if rows is not None:
                query(
                    tx,
                    "INSERT INTO source_search_results VALUES(:p,:r,:h,:key,CAST(:request AS jsonb),CAST(:rows AS jsonb)) ON CONFLICT DO NOTHING",
                    **self.params,
                    key=key,
                    request=json.dumps(request),
                    rows=json.dumps(rows),
                )
            saved = one(
                tx,
                "SELECT request,results FROM source_search_results WHERE " + WHERE + " AND query_sha256=:key",
                **self.params,
                key=key,
            )
            if saved is not None and saved["request"] != request:
                raise Conflict("source_search_result_binding_changed")
            return saved["results"] if saved is not None else None

    def result_version(self, key, text, within):
        with self.transaction() as (tx, _):
            row = one(
                tx,
                "SELECT request,results FROM source_search_results WHERE " + WHERE + " AND query_sha256=:key",
                **self.params,
                key=key,
            )
            if (
                row is None
                or row["request"]["query"] != text
                or row["request"]["within"] != within
                or row["request"].get("retrieval_policy") != self.profile.get("retrieval_policy")
            ):
                raise Conflict("source_search_result_version_mismatch")
            return row["results"]
