"""Content-addressed document computation, independent of runs and local source labels."""

import json
from contextlib import contextmanager
from hashlib import sha256

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.database import one, query
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import storage_profile
from podgen.retrieval.lexical import words

DOCUMENT = "project_id=:p AND document_key=:document"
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


def encode_chunks(ranges, vectors, texts, cursor):
    """Prepare a bounded projection batch outside its publication locks."""
    chunks = []
    for (start, end), vector, text in zip(ranges, vectors, texts, strict=True):
        if not 0 <= start < end <= cursor:
            raise Conflict("source_search_chunk_range_invalid")
        if len(text) != end - start:
            raise Conflict("source_search_chunk_text_length_mismatch")
        tokens = words(text)
        chunks.append(
            dict(
                start=start,
                stop=end,
                text=text.casefold(),
                terms=sorted(set(tokens)),
                phrase=" ".join(tokens),
                vector=json.dumps(vector.tolist()),
                passage=sha256(text.encode()).hexdigest(),
            )
        )
    return json.dumps(chunks)


class DocumentProjection:
    def __init__(self, index):
        self.index = index

    def lock_key(self, key):
        return f"source-document:{self.index.journal.project}:{key}"

    def restored(self, tx, sources):
        """Check existing run labels against their immutable Unicode projections."""
        rows = query(
            tx,
            """SELECT m.source_id, d.* FROM source_search_memberships m
               JOIN source_search_documents d USING(project_id,document_key)
               WHERE m.project_id=:p AND m.shared_input_record_id=:r AND m.profile_sha256=:h
                 AND m.source_id=ANY(:ids) ORDER BY d.document_key,m.source_id FOR SHARE OF d,m""",
            **self.index.params,
            ids=list(sources),
        ).mappings()
        ready = {}
        for row in rows:
            name = row["source_id"]
            # The original builder measured the length and detected the language from
            # the exact retained UTF-8 bytes. Both belong to the key, including on resume.
            key = _key(sources[name], row["source_length"], self.index.profile, row["language"])
            if (
                row["source_sha256"] != sources[name]
                or row["profile_sha256"] != self.index.params["h"]
                or row["profile"] != self.index.storage_profile
                or row["document_key"] != key
            ):
                raise Conflict("source_search_document_binding_changed")
            if row["completed"]:
                ready[name] = key
        return ready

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
        if (row["source_sha256"], row["source_length"], row["profile"], row["language"]) != (
            doc.digest,
            len(doc.text),
            self.index.storage_profile,
            language,
        ):
            raise Conflict("source_search_document_binding_changed")

    @contextmanager
    def lock(self, key):
        # Inference holds a session lock, never a database transaction. Withdrawal
        # can commit while inference runs; the next authorized batch will fail.
        repo = self.index.journal.repo
        with repo.database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as tx:
            lock_key = self.lock_key(key)
            held = one(tx, "SELECT pg_try_advisory_lock(hashtextextended(:key,0)) AS held", key=lock_key)
            if not held["held"]:
                raise RetrievalUnavailable("source_search_document_build_busy")
            try:
                yield
            finally:
                query(tx, "SELECT pg_advisory_unlock(hashtextextended(:key,0))", key=lock_key)

    def begin(self, tx, key, doc, language):
        params = dict(p=self.index.journal.project, document=key)
        row = one(tx, "SELECT * FROM source_search_documents WHERE " + DOCUMENT, **params)
        if row is not None:
            self.validate(row, doc, language)
            return dict(row)
        query(
            tx,
            "INSERT INTO source_search_documents(project_id,document_key,source_sha256,source_length,profile_sha256,profile,language) "
            "VALUES(:p,:document,:sha,:length,:h,CAST(:profile AS jsonb),:language)",
            **params,
            sha=doc.digest,
            length=len(doc.text),
            h=self.index.params["h"],
            profile=json.dumps(self.index.storage_profile),
            language=language,
        )
        return dict(cursor_position=0, completed=False, chunk_count=0)

    def append(self, tx, key, language, chunks, *, previous, cursor):
        # PostgreSQL rechecks the cursor predicate after a concurrent update.
        # No winner means no INSERT. A failed chunk rolls back the cursor too.
        result = one(
            tx,
            """WITH advanced AS (
                 UPDATE source_search_documents SET cursor_position=:cursor,
                   chunk_count=chunk_count+jsonb_array_length(CAST(:chunks AS jsonb)),
                   completed=source_length=:cursor
                 WHERE project_id=:p AND document_key=:document AND language=:language
                   AND NOT completed AND cursor_position=:previous AND source_length>=:cursor
                 RETURNING project_id,document_key,language
               ), published AS (
                 INSERT INTO source_search_document_chunks
                 SELECT d.project_id,d.document_key,c.start,c.stop,d.language,
                        to_tsvector(CAST(:config AS regconfig),c.text),
                        c.terms,c.phrase,CAST(c.vector AS vector),c.passage
                 FROM advanced d CROSS JOIN jsonb_to_recordset(CAST(:chunks AS jsonb)) AS c(
                      start integer,stop integer,text text,terms text[],
                      phrase text,vector text,passage text)
               )
               SELECT 1 FROM advanced""",
            p=self.index.journal.project,
            document=key,
            previous=previous,
            cursor=cursor,
            language=language,
            config={"en": "english", "ru": "russian"}.get(language, "simple"),
            chunks=chunks,
        )
        if result is None:
            raise RetrievalUnavailable("source_search_build_cursor_changed")

    def finish_empty(self, tx, key):
        query(
            tx,
            "UPDATE source_search_documents SET completed=true WHERE "
            + DOCUMENT
            + " AND source_length=0 AND cursor_position=0",
            p=self.index.journal.project,
            document=key,
        )
