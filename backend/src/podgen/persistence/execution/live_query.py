"""Intersect prepared requirements with live denials in the current transaction."""

_TOPOLOGY = """
WITH requested AS NOT MATERIALIZED (
 {requested}
), owners AS MATERIALIZED (
 -- Seek the next distinct owner in the resource index. Reading every resource
 -- here would make an evaluator's role check proportional to document count.
 WITH RECURSIVE next_owner(set_id,owner_id) AS (
   SELECT q.set_id,o.owner_project_id FROM requested q CROSS JOIN LATERAL (
     SELECT owner_project_id FROM execution_input_resources
     WHERE project_id=:p AND set_id=q.set_id ORDER BY owner_project_id LIMIT 1
   ) o
   UNION ALL
   SELECT n.set_id,o.owner_project_id FROM next_owner n CROSS JOIN LATERAL (
     SELECT owner_project_id FROM execution_input_resources WHERE project_id=:p AND set_id=n.set_id
     AND owner_project_id>n.owner_id ORDER BY owner_project_id LIMIT 1
   ) o
 )
 SELECT set_id,owner_id FROM next_owner
), tracked AS MATERIALIZED (
 -- A malformed or incomplete legacy map is never evidence of freshness.
 SELECT q.set_id,o.owner_id,x.owner_versions,
   CASE WHEN jsonb_typeof(x.owner_versions -> o.owner_id::text)='number'
     AND (x.owner_versions ->> o.owner_id::text) ~ '^[0-9]+$'
     AND (x.owner_versions -> o.owner_id::text) <= to_jsonb(p.validity_version)
   THEN (x.owner_versions ->> o.owner_id::text)::bigint END AS version
 FROM requested q LEFT JOIN owners o USING(set_id)
 LEFT JOIN execution_input_expansions x ON x.project_id=:p AND x.set_id=q.set_id
 LEFT JOIN projects p ON p.project_id=o.owner_id
), stale AS (
 SELECT set_id FROM tracked GROUP BY set_id,owner_versions
 HAVING count(version)<>count(*) OR NOT bool_or(owner_id=:p)
   OR owner_versions IS DISTINCT FROM
      jsonb_object_agg(owner_id,version) FILTER (WHERE owner_id IS NOT NULL)
 UNION
 -- Probe the reverse index only for changed subjects. A plain join can scan
 -- all of a set's artifacts even when its owner has no changes.
 SELECT t.set_id FROM tracked t JOIN execution_dependency_changes c
   ON c.project_id=t.owner_id AND c.changed_at>t.version
 CROSS JOIN LATERAL (
   SELECT 1 FROM execution_input_resources r WHERE r.project_id=:p AND r.set_id=t.set_id
     AND r.owner_project_id=c.project_id AND r.resource_kind='artifact' AND r.identity=c.subject_id::text
   LIMIT 1
 ) affected
)
"""

_DECISION = """
, requirements AS NOT MATERIALIZED (
 SELECT r.* FROM requested q JOIN execution_input_resources r ON r.set_id=q.set_id
 WHERE r.project_id=:p AND (q.action OR r.purpose=:reader)
), roles AS MATERIALIZED (
 SELECT o.owner_id,m.role FROM (SELECT DISTINCT owner_id FROM owners) o LEFT JOIN project_members m
 ON m.project_id=o.owner_id AND m.actor_id=:actor
), denied_entries AS MATERIALIZED (
 SELECT d.project_id,d.entry_id FROM execution_entry_denials d JOIN roles ON roles.owner_id=d.project_id
 UNION ALL
 SELECT e.project_id,e.entry_id FROM blob_access_revocations v JOIN roles ON roles.owner_id=v.project_id
 JOIN execution_entries e ON e.project_id=v.project_id AND e.owned_hashes @> ARRAY[v.sha256]
), denied_identities AS MATERIALIZED (
 -- Computed once. Inlined, a generic plan rescans execution_entries for every
 -- requirement row: 23 s for 3,480 requirements against 40K entries.
 SELECT i.project_id,'artifact' AS kind,i.revision_id::text AS identity
 FROM invalidations i JOIN roles ON roles.owner_id=i.project_id WHERE i.category='access'
 UNION ALL
 SELECT w.project_id,'runtime',w.record_id::text
 FROM execution_record_withdrawals w JOIN roles ON roles.owner_id=w.project_id
 UNION ALL
 SELECT l.project_id,CASE WHEN l.runtime_record_id IS NULL THEN 'artifact' ELSE 'runtime' END,
        COALESCE(l.runtime_record_id,l.artifact_revision_id)::text
 FROM denied_entries d JOIN semantic_execution_links l USING(project_id,entry_id)
 UNION ALL
 SELECT c.project_id,'catalog',c.publication_id::text FROM catalog_revocations v
 JOIN catalog_publications c USING(publication_id) JOIN roles ON roles.owner_id=c.project_id
)
SELECT ARRAY(SELECT set_id FROM stale ORDER BY set_id) AS stale_sets, NOT (
 EXISTS(SELECT 1 FROM execution_binding_exceptions e
    JOIN execution_unmatched_bindings b USING(project_id,run_id,set_id,purpose,resource_kind,owner_project_id,identity)
    JOIN requested q ON e.set_id=q.set_id
    WHERE e.project_id=:p AND (q.action OR e.purpose=:reader))
 OR EXISTS(SELECT 1 FROM requirements r JOIN roles m ON m.owner_id=r.owner_project_id
    WHERE r.resource_kind='membership' AND (m.role IS NULL OR
      (r.identity='evaluator' AND (r.purpose<>'evaluation' OR m.role <> ALL(:evaluation_roles)))))
 OR EXISTS(SELECT 1 FROM denied_identities d JOIN requirements r ON r.owner_project_id=d.project_id
    AND r.resource_kind=d.kind AND r.identity=d.identity)
 OR EXISTS(SELECT 1 FROM blob_access_revocations v JOIN requirements r ON r.owner_project_id=v.project_id
    AND r.resource_kind='blob' AND r.binding->>'sha256'=v.sha256)
 OR EXISTS(SELECT 1 FROM (
    SELECT DISTINCT eligible.owner_id AS owner_project_id,r.binding->>'sha256' AS sha
    FROM (
      SELECT o.set_id,o.owner_id,q.action,m.role FROM owners o JOIN requested q USING(set_id)
      JOIN roles m USING(owner_id) WHERE q.action OR :reader<>'evaluation'
        OR m.role IS NULL OR m.role <> ALL(:evaluation_roles)
    ) eligible
    JOIN execution_input_resources r ON r.project_id=:p AND r.set_id=eligible.set_id
      AND r.owner_project_id=eligible.owner_id AND r.resource_kind='blob' AND r.read_required
      AND (eligible.action OR r.purpose=:reader)
      AND (r.purpose<>'evaluation' OR eligible.role IS NULL OR eligible.role <> ALL(:evaluation_roles))
 ) b WHERE EXISTS(SELECT 1 FROM evaluator_protected_hashes h
                  WHERE h.project_id=b.owner_project_id AND h.sha256=b.sha)
        OR EXISTS(SELECT 1 FROM execution_objects e WHERE e.project_id=b.owner_project_id AND e.sha256=b.sha))
) AS allowed
"""


def authorization_sql(count):
    requested = (
        "SELECT CAST(:single_set AS uuid) AS set_id,CAST(:single_action AS boolean) AS action"
        if count == 1
        else "SELECT * FROM unnest(CAST(:sets AS uuid[]),CAST(:actions AS boolean[])) AS q(set_id,action)"
    )
    return _TOPOLOGY.format(requested=requested) + _DECISION


STALE_ROOTS_SQL = (
    _TOPOLOGY.format(requested="SELECT unnest(CAST(:sets AS uuid[])) AS set_id")
    + """
SELECT s.set_id,i.project_id,i.run_id,i.roots FROM stale s
LEFT JOIN execution_input_sets i ON i.project_id=:p AND i.set_id=s.set_id
ORDER BY i.run_id,i.generation
"""
)
