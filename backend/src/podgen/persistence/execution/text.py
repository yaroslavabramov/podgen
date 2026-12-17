"""Verify exact source bindings and prepared access together in the current snapshot."""

from itertools import batched

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.read_authorization import authorization_state, checked_node, read_connection

from .live import authorized_in_snapshot, decision, verify_decision

# The artifact and runtime projections already own the reference-to-file edges.
_BINDINGS = """
SELECT requested.n, i.owner_project_id
FROM jsonb_array_elements(CAST(:pairs AS jsonb)) WITH ORDINALITY AS requested(pair,n)
JOIN writing_inputs boundary ON boundary.id=:last AND boundary.project_id=:p
JOIN writing_inputs i ON i.project_id=:p AND i.run_id=boundary.run_id AND i.id<=boundary.id
    AND i.identity=coalesce(pair->0->>'revision_id',pair->0->>'record_id')
    AND i.binding=pair->0
JOIN blobs b ON b.project_id=i.owner_project_id AND b.storage_key=pair->1->>'storage_key'
    AND b.sha256=pair->1->>'sha256' AND b.byte_length=(pair->1->>'byte_length')::bigint
    AND b.media_type=pair->1->>'media_type'
WHERE (i.resource_kind='artifact' AND EXISTS(
    SELECT FROM artifact_blobs a WHERE a.project_id=b.project_id AND a.storage_key=b.storage_key
    AND a.revision_id=(pair->0->>'revision_id')::uuid))
OR (i.resource_kind='runtime' AND EXISTS(
    SELECT FROM runtime_blob_refs r WHERE r.project_id=b.project_id AND r.storage_key=b.storage_key
    AND r.record_id=(pair->0->>'record_id')::uuid))
"""


def _key(project, last_input_id, reference, blob):
    return ("execution_text_binding", project, last_input_id, reference, blob)


def source_decision(repo, project, requests, source_hashes):
    """Apply project-local text withdrawals in addition to the bound execution checks."""
    sql, params = decision(repo, project, requests)
    if source_hashes:
        sql = f"""SELECT d.allowed AND NOT EXISTS(
            SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=ANY(CAST(:hashes AS text[]))
        ) AS allowed FROM ({sql}) d"""
        params.update(hashes=sorted(source_hashes))
    return sql, params


def check_bindings(repo, tx, project, last_input_id, bindings, *, source_hashes=()):
    from podgen.persistence.database import json_text

    state = authorization_state(repo, tx)
    pending = [
        pair
        for pair in dict.fromkeys(bindings)
        if state is None or _key(project, last_input_id, *pair) not in state.completed
    ]
    check = source_hashes or not authorized_in_snapshot(repo, tx, project, last_input_id)
    if check and not pending:
        sql, params = source_decision(repo, project, [last_input_id], source_hashes)
        verify_decision(repo, tx, project, [last_input_id], query(tx, sql, **params).mappings().one())
    for group in batched(pending, 64):
        pairs = [[item.model_dump(mode="json") for item in pair] for pair in group]
        sql, params = _BINDINGS, dict(p=project)
        if check:
            decision_sql, params = source_decision(repo, project, [last_input_id], source_hashes)
            sql = f"SELECT a.*,b.* FROM ({decision_sql}) a LEFT JOIN ({sql}) b ON true"
        rows = query(tx, sql, **params, last=last_input_id, pairs=json_text(pairs)).mappings().all()
        if check:
            verify_decision(repo, tx, project, [last_input_id], rows[0])
            check = False
        owners = {row["n"]: row["owner_project_id"] for row in rows}
        for n, pair in enumerate(group, 1):
            if n not in owners:
                raise AccessDenied()
            checked_node(repo, tx, _key(project, last_input_id, *pair), lambda value=owners[n]: value)


def authorize_texts(repo, store, run_id, project, bindings):
    last_input_id = store.last_input[run_id]
    with read_connection(repo) as tx:
        bindings = tuple(bindings)
        check_bindings(repo, tx, project, last_input_id, bindings)

        def missing():
            raise AccessDenied()

        return {
            (reference, blob): checked_node(repo, tx, _key(project, last_input_id, reference, blob), missing)
            for reference, blob in bindings
        }


def authorize_text(repo, store, run_id, project, reference, blob):
    return authorize_texts(repo, store, run_id, project, [(reference, blob)])[reference, blob]
