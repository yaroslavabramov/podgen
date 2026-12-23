"""Run-local source search over reusable, atomically published document projections."""

import json
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.persistence.blob_binding import check_bindings
from podgen.persistence.database import one, query
from podgen.persistence.read_authorization import authorized_read, read_connection, read_operation
from podgen.persistence.session_locks import session_locks
from podgen.persistence.text_source import VerifiedText
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import storage_profile
from podgen.retrieval.lexical import words
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.runtime.requests.source_tool_contract import from_manifest
from podgen.writing.source_catalog import Source

from . import search_candidates


def _acquire(repo):
    with read_connection(repo):
        pass


class IndexAccess:
    """Search reads and writes run in a transaction that first checks the actor's project role."""

    def __init__(self, journal, owner: UUID | RuntimeRef):
        self.journal = journal
        # Before writing, research can index a packet directly. Once writing
        # starts, its manifest owns ranking pages.
        if isinstance(owner, UUID):
            self.run_id, self.reference = owner, run_manifest_ref(owner)
        else:
            self.run_id, self.reference = None, owner

    @contextmanager
    def transaction(self):
        journal = self.journal
        with journal.repo.database.transaction() as tx, authorized_read(journal.repo, tx):
            journal.authorize(tx)
            yield tx

    @contextmanager
    def statement(self, ctes, params):
        """Run one projection operation; its CTEs end in `outcome` and may join `granted`."""
        try:
            with self.transaction() as tx:
                sql = f"WITH granted AS (SELECT true),{ctes} SELECT * FROM outcome"
                yield tx, query(tx, sql, **params).mappings().all()
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    def select(self, sql, params):
        ctes = f"outcome AS (SELECT items.* FROM granted CROSS JOIN ({sql}) items)"
        with self.statement(ctes, params) as (_, rows):
            return rows

    @contextmanager
    def read(self, texts=()):
        """Check the role and that each local text belongs to its record; remote reads release the lock."""
        journal = self.journal
        bindings = [
            (text.reference, text.blob)
            for text in texts
            if isinstance(text, VerifiedText)
            and text.project == journal.project
            and text.repo is journal.repo
            and text.prepared == (journal.execution, self.run_id)
        ]

        def acquire(tx):
            journal.authorize(tx)
            check_bindings(journal.repo, tx, journal.project, bindings)

        with read_operation(journal.repo, lock=acquire):
            _acquire(journal.repo)
            yield
            _acquire(journal.repo)


# Bound the SQL parameter payload separately from tokenization and ONNX limits.
MAX_BYTES = 4 * 1024 * 1024


def _encode(batch):
    for (start, end), vector, text in zip(batch.ranges, batch.vectors, batch.texts, strict=True):
        if not 0 <= start < end <= batch.cursor:
            raise Conflict("source_search_chunk_range_invalid")
        if len(text) != end - start:
            raise Conflict("source_search_chunk_text_length_mismatch")
        tokens = words(text)
        yield json.dumps(
            dict(
                start=start,
                stop=end,
                text=text.casefold(),
                terms=sorted(set(tokens)),
                phrase=" ".join(tokens),
                vector=json.dumps(vector.tolist(), separators=(",", ":")),
                passage=sha256(text.encode()).hexdigest(),
            ),
            ensure_ascii=False,
            separators=(",", ":"),
        )


@dataclass
class _Advance:
    language: str
    previous: int
    cursor: int
    chunks: list[str] = field(default_factory=list)


def publications(keyed_batches):
    """Encode outside SQL locks. Preserve whole inference batches when splitting large payloads."""
    pending, size = {}, 0
    for key, batch in keyed_batches:
        if not batch.previous < batch.cursor <= len(batch.doc.text):
            raise Conflict("source_search_build_cursor_invalid")
        chunks = list(_encode(batch))
        length = sum(len(value.encode()) + 1 for value in chunks) + 2
        if length > MAX_BYTES:
            raise Conflict("source_search_build_batch_too_large")
        if pending and size + length > MAX_BYTES:
            yield pending
            pending, size = {}, 0
        advance = pending.setdefault(key, _Advance(batch.language, batch.previous, batch.previous))
        if (advance.language, advance.cursor) != (batch.language, batch.previous):
            raise Conflict("source_search_build_cursor_invalid")
        advance.chunks.extend(chunks)
        advance.cursor = batch.cursor
        size += length
    if pending:
        yield pending


def append(access, advances):
    # Each document appears once. PostgreSQL rechecks its cursor predicate on a race.
    # A missed cursor or any failed chunk rolls back the entire publication.
    ctes = """batch AS MATERIALIZED (
             SELECT * FROM unnest(CAST(:keys AS text[]),CAST(:languages AS text[]),
               CAST(:previous AS integer[]),CAST(:cursors AS integer[]),CAST(:chunks AS jsonb[]))
               AS v(document_key,language,previous,position_after,chunks)
           ), advanced AS (
             UPDATE source_search_documents d SET cursor_position=b.position_after,
               chunk_count=d.chunk_count+jsonb_array_length(b.chunks),
               completed=d.source_length=b.position_after
             FROM batch b CROSS JOIN granted WHERE d.project_id=:p AND d.document_key=b.document_key AND d.language=b.language
               AND NOT d.completed AND d.cursor_position=b.previous AND d.source_length>=b.position_after
             RETURNING d.project_id,d.document_key,d.language,b.chunks
           ), published AS (
             INSERT INTO source_search_document_chunks
             SELECT d.project_id,d.document_key,c.start,c.stop,d.language,
                    to_tsvector(CASE d.language WHEN 'en' THEN 'english'::regconfig
                      WHEN 'ru' THEN 'russian'::regconfig ELSE 'simple'::regconfig END,c.text),
                    c.terms,c.phrase,CAST(c.vector AS vector),c.passage
             FROM advanced d CROSS JOIN jsonb_to_recordset(d.chunks) AS c(
                  start integer,stop integer,text text,terms text[],
                  phrase text,vector text,passage text)
           ), outcome AS (SELECT document_key FROM advanced)"""
    params = dict(
        p=access.journal.project,
        keys=list(advances),
        previous=[v.previous for v in advances.values()],
        cursors=[v.cursor for v in advances.values()],
        languages=[v.language for v in advances.values()],
        chunks=["[" + ",".join(v.chunks) + "]" for v in advances.values()],
    )
    with access.statement(ctes, params) as (_, rows):
        if {row["document_key"] for row in rows} != advances.keys():
            raise RetrievalUnavailable("source_search_build_cursor_changed")


VERSION = "source-document-projection/1"


def identity(doc, profile, language):
    return _key(doc.digest, len(doc.text), profile, language)


def _key(sha, length, profile, language):
    # The explicit result policy changes ranking, never document computation.
    return digest(
        dict(
            version=VERSION,
            source_sha256=sha,
            source_length=length,
            profile=storage_profile(profile),
            language=language,
            coordinates="python-unicode-codepoints/1",
        )
    )


class DocumentProjection:
    def __init__(self, index):
        self.index = index

    def lock_key(self, key):
        return f"source-document:{self.index.journal.project}:{key}"

    def restored(self, tx, sources):
        """Restore verified text by content. A label only exists within the current corpus."""
        rows = query(
            tx,
            """SELECT * FROM source_search_documents
               WHERE project_id=:p AND profile_sha256=:h AND completed
                 AND source_sha256=ANY(:digests) ORDER BY document_key FOR SHARE""",
            **self.index.params,
            digests=list(set(sources.values())),
        ).mappings()
        keys = {}
        for row in rows:
            sha = row["source_sha256"]
            key = _key(sha, row["source_length"], self.index.profile, row["language"])
            if row["profile"] != self.index.storage_profile or row["document_key"] != key:
                raise Conflict("source_search_document_binding_changed")
            # If multiple languages were indexed, choose from a real text sample.
            keys[sha] = key if sha not in keys else None
        return {name: keys[sha] for name, sha in sources.items() if keys.get(sha)}

    def prepared(self, tx, documents):
        """Inspect a bounded set under the same locks used by individual builders."""
        if not documents:
            return set()
        keys = sorted(documents)
        held = one(
            tx,
            "SELECT bool_and(pg_try_advisory_xact_lock(hashtextextended(lock_key,0))) AS held "
            "FROM unnest(CAST(:keys AS text[])) AS locks(lock_key)",
            keys=[self.lock_key(key) for key in keys],
        )
        if not held["held"]:
            raise RetrievalUnavailable("source_search_document_build_busy")
        rows = query(
            tx,
            "SELECT * FROM source_search_documents WHERE project_id=:p AND document_key=ANY(:keys)",
            p=self.index.journal.project,
            keys=keys,
        ).mappings()
        ready = set()
        for row in rows:
            key = row["document_key"]
            self.validate(row, *documents[key])
            if row["completed"]:
                ready.add(key)
        return ready

    def validate(self, row, doc, language):
        if (
            row["source_sha256"],
            row["source_length"],
            row["profile_sha256"],
            row["profile"],
            row["language"],
        ) != (
            doc.digest,
            len(doc.text),
            self.index.params["h"],
            self.index.storage_profile,
            language,
        ):
            raise Conflict("source_search_document_binding_changed")

    @contextmanager
    def lock(self, keys):
        with session_locks(
            self.index.journal.repo.database,
            [self.lock_key(key) for key in sorted(keys)],
            busy=RetrievalUnavailable("source_search_document_build_busy"),
        ):
            yield

    def begin(self, documents):
        # The session lock covers the re-read. A different run may have finished
        # since preparation. New rows are visible to this statement via RETURNING.
        ctes = """inserted AS (
                 INSERT INTO source_search_documents(
                   project_id,document_key,source_sha256,source_length,profile_sha256,profile,language)
                 SELECT :p,k,sha,n,:h,CAST(:profile AS jsonb),language
                 FROM granted CROSS JOIN unnest(CAST(:keys AS text[]),CAST(:digests AS text[]),
                   CAST(:lengths AS integer[]),CAST(:languages AS text[])) AS v(k,sha,n,language)
                 ON CONFLICT DO NOTHING RETURNING *
               ), outcome AS (
                 SELECT * FROM inserted UNION ALL
                 SELECT d.* FROM granted CROSS JOIN source_search_documents d
                 WHERE d.project_id=:p AND d.document_key=ANY(:keys)
               )"""
        params = dict(
            self.index.params,
            profile=json.dumps(self.index.storage_profile),
            keys=list(documents),
            digests=[doc.digest for doc, _ in documents.values()],
            lengths=[len(doc.text) for doc, _ in documents.values()],
            languages=[code for _, code in documents.values()],
        )
        with self.index.access.statement(ctes, params) as (_, rows):
            if {row["document_key"] for row in rows} != documents.keys():
                raise RetrievalUnavailable("source_search_document_build_busy")
            states = {}
            for row in rows:
                key = row["document_key"]
                self.validate(row, *documents[key])
                states[key] = {field: row[field] for field in ("cursor_position", "completed", "chunk_count")}
        return states

    def finish_empty(self, key):
        ctes = """outcome AS (
            UPDATE source_search_documents SET completed=true FROM granted
            WHERE project_id=:p AND document_key=:document AND source_length=0 AND cursor_position=0
            RETURNING document_key
        )"""
        with self.index.access.statement(ctes, dict(p=self.index.journal.project, document=key)):
            pass


class RunIndexer:
    def __init__(self, index, profile, models=None):
        from podgen.retrieval.config import validate

        self.index, self.profile, self._models = index, validate(profile), models
        self.pending, self.seen, self.builder, self.current = deque(), set(), None, None
        self.prepared = deque()
        self.diagnostics = []

    @classmethod
    def for_run(cls, journal, materials, manifest):

        retrieval = (from_manifest(manifest) or {}).get("retrieval")
        if not retrieval:
            return None
        index = StreamingSearchIndex(
            journal, materials.shared_ref, retrieval, reopen=bool(materials.runtime_admissions)
        )
        return cls(index, retrieval)

    @property
    def search(self):
        if self._models is None:
            from podgen.retrieval.assets import cache_root
            from podgen.retrieval.onnx_models import models

            self._models = models(str(cache_root()))
        return SimpleNamespace(index=self.index, models=self._models, profile=self.profile)

    def add(self, admission):
        if admission.source_id in self.seen or admission.catalog.get("kind") == "research_report":
            return

        self.seen.add(admission.source_id)
        self.pending.append((admission.source_id, Source(admission.title, admission.text, admission.sha256)))

    def _prepare(self, group):
        from podgen.retrieval.streaming_build import pending_documents

        try:
            self.prepared.extend(pending_documents(self.index, group))
        except (RetrievalUnavailable, Conflict) as error:
            # A busy document should not discard the rest of a preparation batch.
            if len(group) == 1:
                self.diagnostics.append(dict(source_id=group[0][0], error=str(error)))
            else:
                for source in group:
                    self._prepare([source])

    def step(self):
        """Embed one batch. False when nothing is left or indexing has stopped."""
        from podgen.retrieval.streaming_build import PREPARE_BATCH, steps

        while True:
            if self.builder is None:
                while not self.prepared and self.pending:
                    self._prepare(
                        [self.pending.popleft() for _ in range(min(PREPARE_BATCH, len(self.pending)))]
                    )
                if not self.prepared:
                    return False
                self.current = self.prepared.popleft()
            try:
                if self.builder is None:
                    self.builder = steps(self.search, *self.current)
                next(self.builder)
                return True
            except StopIteration:
                self.builder = self.current = None
            except (RetrievalUnavailable, Conflict) as error:
                self.diagnostics.append(dict(source_id=self.current[0], error=str(error)))
                self.builder = self.current = None

    def pause(self):
        # Release the document lock before tools fetch pages; the cursor is committed.
        if self.builder is not None:
            self.builder.close()
            self.prepared.appendleft(self.current)
            self.builder = self.current = None

    def fail(self, error):
        """Stop preparing; the stage's own refresh indexes whatever is left."""
        self.diagnostics.append(dict(error=type(error).__name__ + ": " + str(error)[:300]))
        self.pending.clear()
        self.prepared.clear()
        if self.builder is not None:
            try:
                self.builder.close()
            except Exception as closing:
                self.diagnostics.append(dict(error=type(closing).__name__))
        self.builder = self.current = None

    def drain(self):
        while self.step():
            pass


WHERE = "project_id=:p AND shared_input_record_id=:r AND profile_sha256=:h"


class StreamingSearchIndex:
    def __init__(self, journal, owner, profile, *, reopen=False):
        self.journal, self.profile = journal, profile
        self.storage_profile = storage_profile(profile)
        self.access = IndexAccess(journal, owner)
        self.params = dict(
            p=journal.project, r=self.access.reference.record_id, h=digest(self.storage_profile)
        )
        self.projections = DocumentProjection(self)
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
        states = self.projections.begin(unique)
        # Registration is valid only after commit. All aliases are now bound,
        # but a shared projection needs exactly one active builder.
        self.document_keys.update(labels)
        return {source: states.pop(key, None) for source, key in labels.items()}

    def restore_documents(self, documents):
        """Skip old language samples only for content-bound sources in this run."""
        from podgen.persistence.source_reading import read_sources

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
        with self.transaction() as tx:
            with read_sources(sources.values(), prefetch_all=True):
                for doc in sources.values():
                    doc.text.authorize()
            ready = self.projections.restored(tx, identities)
        self.document_keys.update(ready)
        return set(ready)

    def _identities(self, documents):
        if len(documents) > 64:
            raise Conflict("source_search_prepare_batch_too_large")
        keys, unique = {}, {}
        for source_id, doc, language in documents:
            key = identity(doc, self.profile, language)
            if self.document_keys.get(source_id, key) != key or keys.setdefault(source_id, key) != key:
                raise Conflict("source_search_document_binding_changed")
            unique[key] = doc, language
        return keys, unique

    def prepare_documents(self, documents):
        """Bind one bounded metadata batch, reusing completed work before inference."""
        keys, unique = self._identities(documents)
        with self.transaction() as tx:
            completed = self.projections.prepared(tx, unique)
            ready = {source: key for source, key in keys.items() if key in completed}
        self.document_keys.update(ready)
        return set(ready)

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

    def scope(self, allowed):
        labels = sorted(self.document_keys.keys() & allowed)
        return dict(self.params, labels=labels, keys=[self.document_keys[name] for name in labels])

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
            with self.access.statement(ctes, payload) as (tx, inserted):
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

    def result_version(self, key, request, documents):
        row = self._saved(key)
        if row is None or any(
            row["request"].get(field) != request.get(field)
            for field in ("query", "within", "ranking", "retrieval_policy")
        ):
            raise Conflict("source_search_result_version_mismatch")
        from podgen.retrieval.streaming import revision

        saved = row["request"]
        if saved["revision"] != revision(documents, saved["document_count"]):
            raise Conflict("source_search_document_binding_changed")
        return row["results"]

    def candidates(self, text, vector, allowed, limit, *, group_exact=False):
        return search_candidates.hybrid(self, text, vector, allowed, limit, group_exact=group_exact)

    def keywords(self, text, allowed, limit, *, group_exact):
        return search_candidates.keywords(self, text, allowed, limit, group_exact=group_exact)
