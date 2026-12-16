"""Adopt content-identical legacy computation inside an authorized destination transaction."""

from uuid import UUID

from podgen.domain.errors import Conflict
from podgen.persistence.database import one, query

LEGACY = "project_id=:p AND shared_input_record_id=:legacy_scope AND profile_sha256=:h AND source_id=:legacy_source"


def _candidate(condition):
    # The outer claim has already checked project access. Keep both lookups
    # indexed, without sorting the complete history of a popular document.
    return f"""(
        SELECT jsonb_build_object(
            'shared_input_record_id',i.shared_input_record_id,'source_id',i.source_id,
            'chunk_count',i.chunk_count,'cursor_position',b.cursor_position,'completed',b.completed)
        FROM source_search_indexes i JOIN source_search_builds b
            USING(project_id,shared_input_record_id,profile_sha256,source_id)
        WHERE i.project_id=d.project_id AND i.source_sha256=d.source_sha256
          AND i.source_length=d.source_length AND i.profile_sha256=d.profile_sha256
          AND i.profile=d.profile AND i.language=d.language AND {condition}
        LIMIT 1 FOR SHARE OF i,b
    )"""


# Completed projection data is reusable by content. Only this run's matching
# labels may contribute a partial cursor. COALESCE avoids the second probe on a hit.
_COMPLETE = _candidate("b.completed AND b.cursor_position=i.source_length")
_PARTIAL = _candidate(
    """NOT b.completed AND b.cursor_position<i.source_length AND i.shared_input_record_id=:r
       AND i.source_id IN (SELECT source_id FROM labels WHERE document_key=d.document_key)
       ORDER BY array_position(CAST(:sources AS text[]),i.source_id)"""
)
CANDIDATE = f"""CASE WHEN d.cursor_position=0 AND NOT d.completed
                   THEN coalesce({_COMPLETE},{_PARTIAL}) END"""


def adopt(index, tx, key, language, row):
    params = dict(
        p=index.params["p"],
        h=index.params["h"],
        legacy_scope=UUID(row["shared_input_record_id"]),
        legacy_source=row["source_id"],
    )
    # Validate actual chunk membership, coordinates and language before copying;
    # descriptor equality alone does not establish a complete legacy projection.
    chunks = one(
        tx,
        "SELECT count(*) AS actual_count,coalesce(bool_and(start_offset>=0 AND "
        "end_offset>start_offset AND end_offset<=:cursor AND language=:language),true) AS valid "
        "FROM source_search_chunks WHERE " + LEGACY,
        **params,
        cursor=row["cursor_position"],
        language=language,
    )
    if chunks["actual_count"] != row["chunk_count"] or not chunks["valid"]:
        raise Conflict("source_search_legacy_chunk_count_mismatch")
    copied = query(
        tx,
        "INSERT INTO source_search_document_chunks "
        "SELECT project_id,:document,start_offset,end_offset,language,lexical,exact_terms,phrase_text,embedding,passage_sha256 "
        "FROM source_search_chunks WHERE " + LEGACY,
        **params,
        document=key,
    ).rowcount
    if copied != row["chunk_count"]:
        raise Conflict("source_search_legacy_chunk_count_mismatch")
    query(
        tx,
        "UPDATE source_search_documents SET cursor_position=:cursor,completed=:done,chunk_count=:count "
        "WHERE project_id=:p AND document_key=:document",
        p=index.params["p"],
        document=key,
        cursor=row["cursor_position"],
        done=row["completed"],
        count=copied,
    )
