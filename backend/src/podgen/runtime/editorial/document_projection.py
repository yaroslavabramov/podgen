"""Content-addressed document computation, independent of runs and local source labels."""

import json
from contextlib import contextmanager

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.database import one, query
from podgen.persistence.session_locks import session_locks
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import storage_profile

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
        with self.index.access.statement(ctes, params) as (_, _, rows):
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
