"""Withdraw a source and its dependants when an explicit withdrawal is requested."""

from uuid import uuid4

from podgen.domain.errors import AccessDenied, ContractError

from .database import query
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
    # UNION terminates shared and circular paths. Only files in project storage
    # participate here. A writing record is affected through its actual input set.
    query(
        tx,
        """
        WITH RECURSIVE affected(kind,id,sha) AS (
            SELECT 'artifact'::text,CAST(:revision AS uuid),NULL::text
            UNION
            SELECT link.* FROM affected a CROSS JOIN LATERAL (
                SELECT 'artifact',consumer_id,NULL::text FROM revision_links
                    WHERE project_id=:p AND a.kind='artifact' AND input_id=a.id
                UNION ALL SELECT 'runtime',record_id,NULL FROM runtime_artifact_refs
                    WHERE project_id=:p AND a.kind='artifact' AND revision_id=a.id AND privacy_required
                UNION ALL SELECT 'runtime',record_id,NULL FROM runtime_runtime_refs
                    WHERE project_id=:p AND a.kind='runtime' AND target_record_id=a.id AND privacy_required
                UNION ALL SELECT 'artifact',revision_id,NULL FROM runtime_links
                    WHERE project_id=:p AND a.kind='runtime' AND record_id=a.id AND privacy_required
                UNION ALL SELECT 'blob',NULL,b.sha256 FROM artifact_blobs f JOIN blobs b USING(project_id,storage_key)
                    WHERE f.project_id=:p AND a.kind='artifact' AND f.revision_id=a.id
                UNION ALL SELECT 'blob',NULL,asset->'blob_ref'->>'sha256' FROM catalog_publications c,
                    jsonb_array_elements(c.config->'published_assets') asset
                    WHERE c.project_id=:p AND a.kind='artifact' AND c.revision_id=a.id
                UNION ALL SELECT 'blob',NULL,sha256 FROM runtime_blob_refs
                    WHERE project_id=:p AND a.kind='runtime' AND record_id=a.id AND is_owned
                UNION ALL SELECT 'artifact',f.revision_id,NULL FROM artifact_blobs f JOIN blobs b USING(project_id,storage_key)
                    WHERE f.project_id=:p AND b.sha256=a.sha
                UNION ALL SELECT 'artifact',revision_id,NULL FROM catalog_publications
                    WHERE project_id=:p AND a.kind='blob' AND config->'published_assets' @>
                        jsonb_build_array(jsonb_build_object('blob_ref',jsonb_build_object('sha256',a.sha)))
                UNION ALL SELECT 'runtime',record_id,NULL FROM runtime_blob_refs
                    WHERE project_id=:p AND sha256=a.sha
                UNION ALL SELECT 'input',set_id,NULL FROM execution_input_resources
                    WHERE project_id=:p AND owner_project_id=:p AND resource_kind=a.kind
                      AND (identity=a.id::text OR binding->>'sha256'=a.sha)
                UNION ALL SELECT 'runtime',record_id,NULL FROM runtime_records
                    WHERE project_id=:p AND a.kind='input' AND execution_input_set_id=a.id
                UNION ALL SELECT 'entry',entry_id,NULL FROM execution_entries
                    WHERE project_id=:p AND a.kind='input' AND input_set_id=a.id
                UNION ALL SELECT 'runtime',runtime_record_id,NULL FROM semantic_execution_links
                    WHERE project_id=:p AND a.kind='entry' AND entry_id=a.id AND runtime_record_id IS NOT NULL
                UNION ALL SELECT 'artifact',artifact_revision_id,NULL FROM semantic_execution_links
                    WHERE project_id=:p AND a.kind='entry' AND entry_id=a.id AND artifact_revision_id IS NOT NULL
            ) link
        ), files AS (
            INSERT INTO blob_access_revocations(project_id,sha256,event_id,reason)
            SELECT :p,sha,:event,:reason FROM affected WHERE kind='blob' ON CONFLICT DO NOTHING
        ), records AS (
            INSERT INTO execution_record_withdrawals(project_id,record_id,event_id,reason)
            SELECT :p,id,:event,:reason FROM affected JOIN runtime_records ON project_id=:p AND record_id=id
              WHERE kind='runtime' AND execution_input_set_id IS NOT NULL ON CONFLICT DO NOTHING
        )
        INSERT INTO execution_entry_denials(project_id,entry_id,event_id,reason)
        SELECT :p,id,:event,:reason FROM affected WHERE kind='entry' ON CONFLICT DO NOTHING
        """,
        p=project_id,
        revision=revision_id,
        event=event_id,
        reason=reason,
    )
