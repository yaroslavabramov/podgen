"""Content-addressed document computation, independent of runs and local source labels."""

import json
from contextlib import contextmanager

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.database import one, query
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import storage_profile

from .legacy_source_index import CANDIDATE, adopt
from .source_search_membership import register_dependencies, verify_bindings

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
        # A single autocommit session holds the document locks across local inference.
        # Only the short metadata transactions take project or membership locks.
        repo = self.index.journal.repo
        with repo.database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as tx:
            try:
                locks = query(
                    tx,
                    """SELECT k,pg_try_advisory_lock(hashtextextended(k,0)) AS held
                       FROM unnest(CAST(:keys AS text[])) AS v(k)""",
                    keys=[self.lock_key(key) for key in sorted(keys)],
                ).mappings()
                held = [row["k"] for row in locks if row["held"]]
            except BaseException:
                # A cancelled statement may have acquired an unknown prefix of session locks.
                tx.invalidate()
                raise
            try:
                if len(held) != len(keys):
                    raise RetrievalUnavailable("source_search_document_build_busy")
                yield
            finally:
                if held:
                    try:
                        query(
                            tx,
                            """SELECT pg_advisory_unlock(hashtextextended(k,0))
                               FROM unnest(CAST(:keys AS text[])) AS v(k)""",
                            keys=held,
                        )
                    except BaseException:
                        tx.invalidate()
                        raise

    def begin(self, documents, labels):
        # The session lock covers the re-read. A different run may have finished
        # since preparation. New rows are visible to this statement via RETURNING.
        ctes = f"""labels AS MATERIALIZED (
                 SELECT * FROM unnest(CAST(:sources AS text[]),CAST(:members AS text[]))
                   AS v(source_id,document_key)
               ), inserted AS (
                 INSERT INTO source_search_documents(
                   project_id,document_key,source_sha256,source_length,profile_sha256,profile,language)
                 SELECT :p,k,sha,n,:h,CAST(:profile AS jsonb),language
                 FROM granted CROSS JOIN unnest(CAST(:keys AS text[]),CAST(:digests AS text[]),
                   CAST(:lengths AS integer[]),CAST(:languages AS text[])) AS v(k,sha,n,language)
                 ON CONFLICT DO NOTHING RETURNING *
               ), documents AS MATERIALIZED (
                 SELECT * FROM inserted UNION ALL
                 SELECT d.* FROM granted CROSS JOIN source_search_documents d
                 WHERE d.project_id=:p AND d.document_key=ANY(:keys)
               ), assigned AS (
                 INSERT INTO source_search_memberships
                 SELECT :p,:r,:h,l.source_id,l.document_key FROM labels l JOIN documents USING(document_key)
                 ON CONFLICT DO NOTHING RETURNING source_id,document_key
               ), outcome AS (
                 SELECT d.*,ARRAY(SELECT source_id FROM assigned a WHERE a.document_key=d.document_key) AS added,
                        {CANDIDATE} AS legacy
                 FROM documents d
               )"""
        params = dict(
            self.index.params,
            profile=json.dumps(self.index.storage_profile),
            keys=list(documents),
            digests=[doc.digest for doc, _ in documents.values()],
            lengths=[len(doc.text) for doc, _ in documents.values()],
            languages=[code for _, code in documents.values()],
            sources=list(labels),
            members=list(labels.values()),
        )
        with self.index.access.statement(ctes, params) as (tx, hashes, rows):
            if {row["document_key"] for row in rows} != documents.keys():
                raise RetrievalUnavailable("source_search_document_build_busy")
            register_dependencies(self.index, tx, hashes)
            added = {source for row in rows for source in row["added"]}
            verify_bindings(self.index, tx, labels, added)
            states = {}
            for row in rows:
                key = row["document_key"]
                self.validate(row, *documents[key])
                state = row["legacy"] or row
                if row["legacy"] is not None:
                    adopt(self.index, tx, key, row["language"], state)
                states[key] = {
                    field: state[field] for field in ("cursor_position", "completed", "chunk_count")
                }
        return states, hashes

    def finish_empty(self, key):
        ctes = """outcome AS (
            UPDATE source_search_documents SET completed=true FROM granted
            WHERE project_id=:p AND document_key=:document AND source_length=0 AND cursor_position=0
            RETURNING document_key
        )"""
        with self.index.access.statement(ctes, dict(p=self.index.journal.project, document=key)):
            pass
