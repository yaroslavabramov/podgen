"""Run-local search authority over reusable, atomically published document projections."""

import json
from contextlib import contextmanager

from sqlalchemy.exc import SQLAlchemyError

from podgen.domain.errors import Conflict
from podgen.persistence.database import one
from podgen.retrieval import RetrievalUnavailable

from .document_projection import DocumentProjection, identity
from .legacy_source_index import adopt as adopt_legacy
from .source_search_index import WHERE, PostgresSearchIndex
from .source_search_membership import bind, register_dependencies
from .source_search_publication import append, publications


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
        with self.transaction() as (tx, hashes):
            states = self.projections.begin(tx, unique)
            register_dependencies(self, tx, hashes)
            bind(self, tx, labels)
            adopt_legacy(self, tx, unique, labels, states)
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
            with self.transaction() as (tx, _):
                append(tx, self.journal.project, advances)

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

    def _saved(self, key):
        try:
            rows = self.access.select(
                "SELECT request,results FROM source_search_results WHERE " + WHERE + " AND query_sha256=:key",
                dict(self.params, key=key),
            )
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error
        return rows[0] if rows else None

    def result(self, key, request, rows=None):
        if rows is None:
            saved = self._saved(key)
        else:
            params = dict(self.params, key=key)
            payload = dict(request=json.dumps(request), rows=json.dumps(rows))
            with self.transaction() as (tx, _):
                saved = one(
                    tx,
                    """INSERT INTO source_search_results
                       VALUES(:p,:r,:h,:key,CAST(:request AS jsonb),CAST(:rows AS jsonb))
                       ON CONFLICT DO NOTHING RETURNING request,results""",
                    **params,
                    **payload,
                )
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
