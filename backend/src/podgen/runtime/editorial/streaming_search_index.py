"""Run-local search authority over reusable, atomically published document projections."""

import json
from contextlib import contextmanager

from sqlalchemy.exc import SQLAlchemyError

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.database import one
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import storage_profile

from .document_projection import DocumentProjection, identity
from .source_search_access import IndexAccess
from .source_search_membership import WHERE, bind, register_dependencies
from .source_search_publication import append, publications


class StreamingSearchIndex:
    def __init__(self, journal, shared_input_ref, profile, *, run_id=None, reopen=False):
        from uuid import uuid5

        scope = shared_input_ref
        if run_id is not None:
            scope = journal.record(
                dict(
                    contract="run-source-search-scope/1",
                    run_id=str(run_id),
                    shared_input_ref=shared_input_ref.model_dump(mode="json"),
                ),
                record_id=uuid5(run_id, "source-search-scope/1"),
            )
        self.journal, self.profile = journal, profile
        self.storage_profile = storage_profile(profile)
        self.access = IndexAccess(journal, scope)
        self.params = dict(p=journal.project, r=scope.record_id, h=digest(self.storage_profile))
        self.projections = DocumentProjection(self)
        self.registered_dependencies = set()
        self.document_keys = {}
        self.reopen = reopen

    @contextmanager
    def read_scope(self, texts):
        try:
            with self.access.read(texts):
                yield
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    def check_access(self):
        try:
            with self.access.transaction():
                pass
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    def has_document(self, source_id, doc, ranges, language):
        """The whole-document tokenizer supplies its offsets before inference."""
        if not self.prepare_documents([(source_id, doc, language)]):
            return False
        rows = self.access.select(
            """SELECT start_offset,end_offset FROM source_search_document_chunks
               WHERE project_id=:p AND document_key=:key ORDER BY start_offset""",
            dict(p=self.journal.project, key=self.document_keys[source_id]),
        )
        if [(row["start_offset"], row["end_offset"]) for row in rows] != ranges:
            raise RetrievalUnavailable("source_search_index_binding_mismatch")
        return True

    def add_document(self, source_id, doc, ranges, language, vectors):
        """Publish whole-document offsets through the same bounded cursor as streaming builds."""
        with self.document(source_id, doc, language) as state:
            if state["completed"]:
                return
            if not doc.text:
                self.finish_empty(source_id)
                return
            cursor = state["cursor_position"]
            for offset in range(state["chunk_count"], max(len(ranges), 1), 32):
                part = ranges[offset : offset + 32]
                end = len(doc.text) if offset + 32 >= len(ranges) else part[-1][1]
                self.append_batch(
                    source_id, doc, part, language, vectors[offset : offset + 32], previous=cursor, cursor=end
                )
                cursor = end

    @contextmanager
    def transaction(self):
        try:
            with self.access.transaction() as current:
                yield current
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    @contextmanager
    def document(self, source_id, doc, language):
        with self.claim_documents([(source_id, doc, language)]) as states:
            yield states[source_id]

    @contextmanager
    def claim_documents(self, documents):
        labels, unique = self._identities(documents)
        try:
            with self.projections.lock(unique):
                yield self._begin(labels, unique)
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    def begin_document(self, source_id, doc, language):
        return self._begin(*self._identities([(source_id, doc, language)]))[source_id]

    def _begin(self, labels, unique):
        states, hashes = self.projections.begin(unique, labels)
        # Registration is valid only after commit. All aliases are now bound,
        # but a shared projection needs exactly one active builder.
        self.registered_dependencies.update(hashes)
        self.document_keys.update(labels)
        return {source: states.pop(key, None) for source, key in labels.items()}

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

    def _identities(self, documents):
        if len(documents) > 64:
            raise Conflict("source_search_prepare_batch_too_large")
        self.access.source_hashes.update(doc.digest for _, doc, _ in documents)
        keys, unique = {}, {}
        for source_id, doc, language in documents:
            key = identity(doc, self.profile, language)
            if keys.setdefault(source_id, key) != key:
                raise Conflict("source_search_document_binding_changed")
            unique[key] = doc, language
        return keys, unique

    def prepare_documents(self, documents):
        """Bind one bounded metadata batch, reusing completed work before inference."""
        keys, unique = self._identities(documents)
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
        from podgen.retrieval.streaming_build import InferenceBatch

        if texts is None:
            from podgen.persistence.source_reading import read_sources

            with read_sources([doc]):
                texts = [doc.text[start:end] for start, end in ranges]
        self.append_batches(
            [InferenceBatch(source_id, doc, language, previous, cursor, ranges, texts, vectors)]
        )

    def append_batches(self, batches):
        keyed = []
        for batch in batches:
            key = identity(batch.doc, self.profile, batch.language)
            if self.document_keys.get(batch.source_id) != key:
                raise Conflict("source_search_document_binding_changed")
            keyed.append((key, batch))
        for advances in publications(keyed):
            append(self.access, advances)

    def finish_empty(self, source_id):
        self.projections.finish_empty(self.document_keys[source_id])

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

    def _saved(self, key):
        rows = self.access.select(
            "SELECT request,results FROM source_search_results WHERE " + WHERE + " AND query_sha256=:key",
            dict(self.params, key=key),
        )
        return rows[0] if rows else None

    def result(self, key, request, rows=None):
        if rows is None:
            saved = self._saved(key)
        else:
            params = dict(self.params, key=key)
            payload = dict(params, request=json.dumps(request), rows=json.dumps(rows))
            ctes = """outcome AS (
                INSERT INTO source_search_results
                SELECT :p,:r,:h,:key,CAST(:request AS jsonb),CAST(:rows AS jsonb) FROM granted
                ON CONFLICT DO NOTHING RETURNING request,results
            )"""
            with self.access.statement(ctes, payload) as (tx, _, inserted):
                saved = inserted[0] if inserted else None
                if saved is None:
                    # A concurrent winner becomes visible in this next READ COMMITTED statement.
                    saved = one(
                        tx,
                        "SELECT request,results FROM source_search_results WHERE "
                        + WHERE
                        + " AND query_sha256=:key",
                        **params,
                    )
        if saved is not None and saved["request"] != request:
            raise Conflict("source_search_result_binding_changed")
        return saved["results"] if saved is not None else None

    def result_version(self, key, text, within):
        row = self._saved(key)
        if (
            row is None
            or row["request"]["query"] != text
            or row["request"]["within"] != within
            or row["request"].get("retrieval_policy") != self.profile.get("retrieval_policy")
        ):
            raise Conflict("source_search_result_version_mismatch")
        return row["results"]

    def candidates(self, text, vector, allowed, limit, *, group_exact=False):
        from .source_search_candidates import candidates

        return candidates(self, text, vector, allowed, limit, group_exact=group_exact)
