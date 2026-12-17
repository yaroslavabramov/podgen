"""Privacy follows provenance AND aliases of identical bytes. Quality never restores access."""

from uuid import uuid4

from podgen.domain.errors import AccessDenied, ContractError

from .database import query
from .privacy_graph import hash_batches, privacy_closure
from .project_access import EVALUATION_ROLES
from .read_authorization import access_mutation


def withdraw_source(repo, project_id, ref, *, reason):
    """Withdraw a source and its derived bytes in a single transaction."""
    if not reason:
        raise ContractError("missing_withdrawal_reason")
    with repo.database.transaction() as tx:
        if repo.authorize_project(tx, project_id) not in EVALUATION_ROLES:
            raise AccessDenied()
        repo._lock(tx, project_id)
        if repo._resolve(tx, project_id, ref)["project_id"] != project_id:
            raise AccessDenied()
        event = uuid4()
        query(
            tx,
            """INSERT INTO invalidations(project_id,event_id,revision_id,reason,category)
                     VALUES(:p,:id,:r,:why,'access')""",
            p=project_id,
            id=event,
            r=ref.revision_id,
            why=reason,
        )
        revoke_content(tx, project_id, ref.revision_id, event, reason)
        return event


@access_mutation
def revoke_content(tx, project_id, revision_id, event_id, reason):
    closure = privacy_closure(tx, project_id, artifact_ids=[revision_id])
    for hashes in hash_batches({value for kind, value in closure if kind == "blob"}):
        query(
            tx,
            """INSERT INTO blob_access_revocations(project_id,sha256,event_id,reason)
               SELECT :p,checksum,:id,:reason FROM unnest(CAST(:hashes AS text[])) AS marked(checksum)
               ON CONFLICT DO NOTHING""",
            p=project_id,
            hashes=hashes,
            id=event_id,
            reason=reason,
        )

    records = [value for kind, value in closure if kind == "runtime"]
    for offset in range(0, len(records), 512):
        query(
            tx,
            """INSERT INTO execution_record_withdrawals(project_id,record_id,event_id,reason)
            SELECT project_id,record_id,:event,:reason FROM runtime_records
            WHERE project_id=:p AND record_id=ANY(CAST(:records AS uuid[]))
              AND execution_input_set_id IS NOT NULL ON CONFLICT DO NOTHING""",
            p=project_id,
            records=records[offset : offset + 512],
            event=event_id,
            reason=reason,
        )

    entries = [value for kind, value in closure if kind == "entry"]
    for offset in range(0, len(entries), 512):
        query(
            tx,
            """INSERT INTO execution_entry_denials(project_id,entry_id,event_id,reason)
            SELECT :p,entry_id,:event,:reason FROM unnest(CAST(:entries AS uuid[])) AS reached(entry_id)
            ON CONFLICT DO NOTHING""",
            p=project_id,
            entries=entries[offset : offset + 512],
            event=event_id,
            reason=reason,
        )
