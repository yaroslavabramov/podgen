"""Publish a poll intent, receipt and cursor together under the same visibility proofs."""

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.domain.references import walk_values

from .database import json_text, one
from .project_access import WRITE_ROLES, locked_member
from .runtime_controls import CONTROL_SCOPE, controls


def append_observation(
    repo, tx, project, run_id, *, roots, revision, updated, intent_ref, receipt_ref, intent, receipt, existing
):
    """A reused body needs a fresh role fence. New bodies are already fenced by blob publication."""
    intent_id, receipt_id = intent_ref.record_id, receipt_ref.record_id
    permitted = {intent_ref}
    if receipt["raw_response_blob"]:
        permitted.add(BlobRef.model_validate(receipt["raw_response_blob"]))
    if any(ref not in permitted for _, _, ref in walk_values(receipt)):
        raise ContractError("hosted_research_invalid_receipt_body")
    gate = locked_member(repo, project) + "," if existing else ""
    allowed = "AND EXISTS (SELECT FROM member WHERE role=ANY(:writers))" if existing else ""
    row = one(
        tx,
        f"""WITH {gate} {CONTROL_SCOPE}, moved AS (
            UPDATE hosted_research_heads SET revision=:next,projection=CAST(:head AS jsonb)
            WHERE project_id=:p AND run_id=:run AND revision=:previous
              AND manifest_record_id=:manifest AND (SELECT allowed FROM complete) {allowed}
            RETURNING project_id
        ), added AS (
            INSERT INTO runtime_records(project_id,record_id,record_kind,payload,audience)
            SELECT project_id,record_id,'tool_execution',payload,'project'
            FROM moved CROSS JOIN (VALUES
                (CAST(:iid AS uuid),CAST(:intent AS json)),
                (CAST(:rid AS uuid),CAST(:receipt AS json))) AS pair(record_id,payload)
            RETURNING record_id
        ) SELECT (SELECT allowed FROM complete) AS allowed,
            {("(SELECT role FROM member)" if existing else "NULL")} AS role,
            (SELECT count(*) FROM added) AS written""",
        p=project,
        actor=repo.actor_id,
        writers=list(WRITE_ROLES),
        run=run_id,
        manifest=roots[0].record_id,
        controls=controls(roots),
        previous=revision,
        next=updated["revision"],
        head=json_text(updated),
        iid=intent_id,
        rid=receipt_id,
        intent=json_text(intent),
        receipt=json_text(receipt),
    )
    if existing:
        repo._require_role(row["role"], write=True)
    if not row["allowed"]:
        raise AccessDenied()
    if row["written"] != 2:
        raise Conflict("hosted_research_head_changed")
    return dict(role=row["role"]), None
