"""Adopt content-identical legacy computation inside an authorized destination transaction."""

import json

from podgen.domain.errors import Conflict
from podgen.persistence.database import one, query

LEGACY = "project_id=:p AND shared_input_record_id=:legacy_scope AND profile_sha256=:h AND source_id=:legacy_source"


def adopt(index, tx, documents, labels, states):
    # Batch the common miss. An exact completed projection wins over partial progress.
    # Partial progress is scoped to the same run and original source label.
    pending = {key for key, row in states.items() if not row["cursor_position"] and not row["completed"]}
    if not pending:
        return
    selector = """
        SELECT v.k,candidate.* FROM unnest(CAST(:keys AS text[]),CAST(:hashes AS text[]),
            CAST(:lengths AS integer[]),CAST(:languages AS text[]),CAST(:labels AS text[]))
            AS v(k,sha,n,language,label)
        CROSS JOIN LATERAL (
          SELECT i.shared_input_record_id,i.source_id,i.chunk_count,b.cursor_position,b.completed
          FROM source_search_indexes i JOIN source_search_builds b
            USING(project_id,shared_input_record_id,profile_sha256,source_id)
          WHERE i.project_id=:p AND i.source_sha256=v.sha AND i.source_length=v.n
            AND i.profile_sha256=:h AND i.profile=CAST(:profile AS jsonb) AND i.language=v.language
            AND {condition}
          LIMIT 1 FOR SHARE OF i,b
        ) candidate"""
    for completed, condition in (
        (True, "b.completed AND b.cursor_position=i.source_length"),
        (
            False,
            "NOT b.completed AND b.cursor_position<i.source_length "
            "AND i.shared_input_record_id=:r AND i.source_id=v.label",
        ),
    ):
        if not pending:
            return
        keys = sorted(pending) if completed else [key for key in labels.values() if key in pending]
        rows = query(
            tx,
            selector.format(condition=condition),
            **index.params,
            keys=keys,
            hashes=[documents[key][0].digest for key in keys],
            lengths=[len(documents[key][0].text) for key in keys],
            languages=[documents[key][1] for key in keys],
            labels=[None] * len(keys)
            if completed
            else [label for label, key in labels.items() if key in pending],
            profile=json.dumps(index.storage_profile),
        ).mappings()
        for row in rows:
            key = row["k"]
            if key in pending:
                _copy(index, tx, key, documents[key][1], row)
                states[key] = dict(row)
                pending.remove(key)


def _copy(index, tx, key, language, row):
    params = dict(
        p=index.params["p"],
        h=index.params["h"],
        legacy_scope=row["shared_input_record_id"],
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
