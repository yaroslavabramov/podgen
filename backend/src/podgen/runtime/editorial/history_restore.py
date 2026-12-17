"""Compact private event indexes; no historical bodies."""

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.private_journal import access, metadata_access
from podgen.persistence.read_authorization import read_connection

BATCH = 64


def _private_projection(fields):
    # Names come exclusively from the versioned control projection in this module's caller.
    values = ",".join(f"'{name}',p.payload->'data'->'{name}'" for name in sorted(fields))
    receipts = ",".join(
        f"'{name}',CASE WHEN p.payload->'data'->'result'->'{name}'->>'read_id' IS NOT NULL "
        f"THEN jsonb_build_object('read_id',p.payload->'data'->'result'->'{name}'->'read_id') END"
        for name in ("passage", "material_passage")
    )
    return f"""(SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'reference',jsonb_build_object('record_kind',e.archive_views->(p.n::int-1)->'record_kind',
                                      'record_id',e.archive_views->(p.n::int-1)->'record_id'),
        'declared_kind',e.archive_views->(p.n::int-1)->'event'->'kind',
        'record',jsonb_build_object('event_kind',p.payload->'event_kind',
            'invocation_id',p.payload->'invocation_id','request_ref',p.payload->'request_ref',
            'data',jsonb_strip_nulls(jsonb_build_object({values},
                'result',jsonb_strip_nulls(jsonb_build_object({receipts})),
                'search_delivery_identity',p.payload->'data'->'search_delivery_identity'))))
        ORDER BY p.n),'[]'::jsonb)
        FROM json_array_elements(e.archive_payloads) WITH ORDINALITY p(payload,n)
        WHERE p.payload->>'event_kind' IS NOT NULL) AS events"""


def records(journal, root, fields, *, restore=None):
    projection = _private_projection(fields)
    cursor, end = 0, None
    while end is None or cursor < end:
        rows = _private_page(journal.repo, journal.project, root, projection, cursor, end)
        if not rows:
            break
        end = rows[0]["last_revision"]
        for row in rows:
            if row["projection_version"] != 3 or not row["balanced"]:
                raise ContractError("unsupported_private_archive_projection")
            for item in row["events"]:
                record = item["record"]
                if record["event_kind"] != item["declared_kind"]:
                    raise Conflict("research_history_event_binding_changed")
                yield RuntimeRef.model_validate(item["reference"]), item["declared_kind"], record
            if restore is not None:
                restore(root, row)
        cursor = rows[-1]["revision"]


@current_inputs
def _private_page(repo, project, root, projection, cursor, end):
    """Refresh stale input membership before releasing any of this page to the iterator."""
    with read_connection(repo) as tx:
        rows = metadata_access.read_entries(
            repo,
            tx,
            project,
            f"""e.entry_id,e.run_id,e.input_set_id,e.revision,e.projection_version,e.archive_views,
                json_array_length(e.archive_payloads)=jsonb_array_length(e.archive_views) AS balanced,
                COALESCE(CAST(:end AS bigint), (SELECT max(revision) FROM execution_entries
                    WHERE project_id=:p AND run_id=:r AND attempt_id=:a)) AS last_revision,
                {projection}""",
            """e.run_id=:r AND e.attempt_id=:a AND e.revision>:cursor AND (CAST(:end AS bigint) IS NULL OR e.revision<=:end)
            ORDER BY e.revision LIMIT :batch""",
            r=root["run_id"],
            a=root["invocation_id"],
            cursor=cursor,
            end=end,
            batch=BATCH,
        )
        if not rows:
            access.run_access(repo, tx, project, root["run_id"])
        return rows
