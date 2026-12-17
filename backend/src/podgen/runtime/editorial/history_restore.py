"""Compact private event indexes; no historical bodies."""

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.private_journal import access, metadata_access
from podgen.persistence.read_authorization import read_connection

BATCH = 64


def _private_projection(fields):
    # Names come exclusively from the versioned control projection in this module's caller.
    values = ",".join(f"'{name}',c.payload->'data'->'{name}'" for name in sorted(fields))
    receipts = ",".join(
        f"'{name}',CASE WHEN c.payload->'data'->'result'->'{name}'->>'read_id' IS NOT NULL "
        f"THEN jsonb_build_object('read_id',c.payload->'data'->'result'->'{name}'->'read_id') END"
        for name in ("passage", "material_passage")
    )
    return f"""jsonb_build_object('event_kind',c.event_kind,
            'invocation_id',c.payload->'invocation_id','request_ref',c.payload->'request_ref',
            'data',jsonb_strip_nulls(jsonb_build_object({values},
                'result',jsonb_strip_nulls(jsonb_build_object({receipts})),
                'search_delivery_identity',c.payload->'data'->'search_delivery_identity'))) AS record"""


def records(journal, root, fields, kinds):
    projection = _private_projection(fields)
    repo, project = journal.repo, journal.project
    cursor, position, end = 0, -1, None
    while True:
        with read_connection(repo) as tx:
            rows = metadata_access.read_entries(
                repo,
                tx,
                project,
                f"""e.run_id,e.last_input_id,e.revision,c.record_kind,c.record_id,c.event_kind,c.position,
                    COALESCE(CAST(:end AS bigint), (SELECT max(revision) FROM execution_entries
                        WHERE project_id=:p AND run_id=:r AND attempt_id=:a)) AS last_revision,
                    {projection}""",
                """e.run_id=:r AND e.attempt_id=:a AND (e.revision,c.position)>(:cursor,:position)
                AND (CAST(:end AS bigint) IS NULL OR e.revision<=:end) AND c.event_kind=ANY(CAST(:kinds AS text[]))
                ORDER BY e.revision,c.position LIMIT :batch""",
                r=root["run_id"],
                a=root["invocation_id"],
                cursor=cursor,
                position=position,
                end=end,
                batch=BATCH,
                kinds=list(kinds),
            )
            if not rows:
                access.run_access(repo, tx, project, root["run_id"])
                return
        end = rows[0]["last_revision"]
        for row in rows:
            yield (
                RuntimeRef(record_id=row["record_id"], record_kind=row["record_kind"]),
                row["event_kind"],
                row["record"],
            )
        if len(rows) < BATCH:
            return
        cursor, position = rows[-1]["revision"], rows[-1]["position"]
