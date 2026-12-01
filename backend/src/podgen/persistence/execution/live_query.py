"""One purpose-preserving authorization over a bounded union of prepared inputs."""

_TEMPLATE = """
WITH requested AS NOT MATERIALIZED (
 {requested}
), expansion AS (
 SELECT x.* FROM execution_input_expansions x JOIN requested q USING(set_id)
 WHERE x.project_id=:p
), stale AS (
 SELECT q.set_id FROM requested q LEFT JOIN expansion x USING(set_id)
 WHERE x.set_id IS NULL
 OR NOT EXISTS(SELECT 1 FROM jsonb_each_text(x.owner_versions))
 OR EXISTS(SELECT 1 FROM jsonb_each_text(x.owner_versions) owner
   LEFT JOIN projects p ON p.project_id=owner.key::uuid
   WHERE p.validity_version IS DISTINCT FROM owner.value::bigint)
 ORDER BY q.set_id LIMIT 1
), resources AS (
 SELECT {distinct} r.resource_kind,r.owner_project_id,r.identity,r.binding,r.read_required,
   CASE WHEN q.action THEN r.purpose ELSE :reader END AS check_purpose
 FROM execution_input_resources r JOIN requested q USING(set_id)
 WHERE r.project_id=:p AND (q.action OR r.purpose=:reader)
), conditions AS (
 SELECT r.*,m.role,
   a.revision_id AS artifact_found,a.artifact_id,a.kind AS artifact_kind,
   runtime.record_id AS runtime_found,runtime.record_kind AS runtime_kind,
   b.storage_key AS blob_found,b.sha256,b.byte_length,b.media_type,
   pub.publication_id AS publication_found,pub.config
 FROM resources r
 LEFT JOIN project_members m ON m.project_id=r.owner_project_id AND m.actor_id=:actor
 LEFT JOIN artifact_revisions a ON r.resource_kind='artifact'
   AND a.project_id=r.owner_project_id AND a.revision_id=CASE WHEN r.resource_kind='artifact' THEN r.identity::uuid END
 LEFT JOIN runtime_records runtime ON r.resource_kind='runtime'
   AND runtime.project_id=r.owner_project_id AND runtime.record_id=CASE WHEN r.resource_kind='runtime' THEN r.identity::uuid END
 LEFT JOIN blobs b ON r.resource_kind='blob' AND b.project_id=r.owner_project_id AND b.storage_key=r.identity
 LEFT JOIN catalog_publications pub ON r.resource_kind='catalog'
   AND pub.project_id=r.owner_project_id AND pub.publication_id=CASE WHEN r.resource_kind='catalog' THEN r.identity::uuid END
)
SELECT (SELECT set_id FROM stale) AS stale_set,
 NOT EXISTS(SELECT 1 FROM conditions c WHERE CASE c.resource_kind
 WHEN 'membership' THEN c.role IS NULL OR (c.identity='evaluator' AND (c.check_purpose<>'evaluation' OR c.role NOT IN ('owner','evaluator','operator')))
 WHEN 'artifact' THEN c.artifact_found IS NULL
   OR c.artifact_id::text IS DISTINCT FROM c.binding->>'artifact_id'
   OR c.artifact_kind IS DISTINCT FROM c.binding->>'kind'
   OR EXISTS(SELECT 1 FROM invalidations i WHERE i.project_id=c.owner_project_id
      AND i.revision_id=c.artifact_found AND i.category='access')
 WHEN 'runtime' THEN c.runtime_found IS NULL OR c.runtime_kind IS DISTINCT FROM c.binding->>'record_kind'
   OR EXISTS(SELECT 1 FROM execution_record_withdrawals w WHERE w.project_id=c.owner_project_id AND w.record_id=c.runtime_found)
   OR EXISTS(SELECT 1 FROM semantic_execution_links l JOIN execution_entries e USING(project_id,entry_id)
      WHERE l.project_id=c.owner_project_id AND l.runtime_record_id=c.runtime_found
        AND (EXISTS(SELECT 1 FROM execution_entry_denials d
          WHERE d.project_id=e.project_id AND d.entry_id=e.entry_id)
        OR EXISTS(SELECT 1 FROM blob_access_revocations v
          WHERE v.project_id=e.project_id AND v.sha256=ANY(e.owned_hashes))))
 WHEN 'blob' THEN c.blob_found IS NULL OR c.sha256 IS DISTINCT FROM c.binding->>'sha256'
   OR c.byte_length IS DISTINCT FROM (c.binding->>'byte_length')::bigint
   OR c.media_type IS DISTINCT FROM c.binding->>'media_type'
   OR EXISTS(SELECT 1 FROM blob_access_revocations v WHERE v.project_id=c.owner_project_id
      AND v.sha256=c.binding->>'sha256')
   OR (c.read_required AND EXISTS(SELECT 1 FROM protected_byte_hashes e
      WHERE e.project_id=c.owner_project_id AND e.sha256=c.binding->>'sha256')
      AND (c.check_purpose<>'evaluation' OR c.role IS NULL OR c.role NOT IN ('owner','evaluator','operator')))
 WHEN 'catalog' THEN c.publication_found IS NULL
   OR NOT(c.config->'allowed_consumer_project_ids' ? (c.binding->>'consumer_project_id'))
   OR EXISTS(SELECT 1 FROM catalog_revocations v WHERE v.publication_id=c.publication_found)
 ELSE false END) AS allowed
"""


def authorization_sql(count):
    # A single set is already unique by purpose/kind/identity. Purpose remains
    # in the union projection as check_purpose, so only mixed sets need DISTINCT.
    return _TEMPLATE.format(
        requested=(
            "SELECT CAST(:single_set AS uuid) AS set_id,CAST(:single_action AS boolean) AS action"
            if count == 1
            else "SELECT * FROM unnest(CAST(:sets AS uuid[]),CAST(:actions AS boolean[])) AS q(set_id,action)"
        ),
        distinct="DISTINCT" if count > 1 else "",
    )
