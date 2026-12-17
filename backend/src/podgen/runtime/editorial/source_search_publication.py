"""Publish contiguous projection ranges under one cursor comparison per document."""

import json
from dataclasses import dataclass, field
from hashlib import sha256

from podgen.domain.errors import Conflict
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.lexical import words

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
    with access.statement(ctes, params) as (_, _, rows):
        if {row["document_key"] for row in rows} != advances.keys():
            raise RetrievalUnavailable("source_search_build_cursor_changed")
