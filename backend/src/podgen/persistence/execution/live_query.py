"""Intersect prepared requirements with live denials in the current transaction."""

from .entry_denials import ENTRY_DENIED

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
 -- Seek the owner's latest change. A range EXISTS can scan an entire
 -- project's older changes for every up-to-date set in a generic plan.
 SELECT t.set_id FROM tracked t
 WHERE CASE WHEN t.version < (
   SELECT changed_at FROM execution_dependency_changes WHERE project_id=t.owner_id
   ORDER BY changed_at DESC LIMIT 1
 ) THEN EXISTS (
   SELECT 1 FROM execution_input_resources r
   WHERE r.project_id=:p AND r.set_id=t.set_id AND r.owner_project_id=t.owner_id
    AND r.resource_kind='artifact'
    AND EXISTS (
      SELECT 1 FROM execution_dependency_changes c WHERE c.project_id=t.owner_id
       AND c.subject_id=r.identity::uuid AND c.changed_at>t.version
    )
 ) END
)
"""

_DECISION = f"""
, owners_live AS MATERIALIZED (
 -- Seek the first key in each owner's indexes. An unordered EXISTS can
 -- scan every other project's denials before finding the first match.
 SELECT o.owner_id,m.role,
   (SELECT event_id FROM invalidations WHERE project_id=o.owner_id ORDER BY event_id LIMIT 1)
     IS NOT NULL AS invalidated,
   (SELECT record_id FROM execution_record_withdrawals WHERE project_id=o.owner_id ORDER BY record_id LIMIT 1)
     IS NOT NULL AS withdrawn,
   (SELECT entry_id FROM execution_entry_denials WHERE project_id=o.owner_id ORDER BY entry_id LIMIT 1)
     IS NOT NULL AS entries,
   (SELECT sha256 FROM blob_access_revocations WHERE project_id=o.owner_id ORDER BY sha256 LIMIT 1)
     IS NOT NULL AS blobs
 FROM (SELECT DISTINCT owner_id FROM owners) o LEFT JOIN project_members m
 ON m.project_id=o.owner_id AND m.actor_id=:actor
), scopes AS MATERIALIZED (
 SELECT t.set_id,q.action,o.*,o.entries OR o.blobs AS check_entries,
   o.role IS NULL OR o.role <> ALL(:evaluation_roles) AS restricted
 FROM tracked t JOIN requested q USING(set_id) JOIN owners_live o USING(owner_id)
), candidates AS MATERIALIZED (
 -- Resolve identities only for live checks and merge shared inputs once.
 SELECT s.owner_id,k.kind,r.subject,r.sha,s.check_entries,s.blobs,bool_or(r.guarded) AS guarded
 FROM scopes s CROSS JOIN LATERAL (VALUES
   ('artifact',s.invalidated OR s.check_entries),
   ('runtime',s.withdrawn OR s.check_entries),
   ('catalog',EXISTS(SELECT 1 FROM catalog_revocations)),
   ('blob',s.blobs OR s.action OR :reader<>'evaluation' OR s.restricted)
 ) k(kind,needed)
 CROSS JOIN LATERAL (
   SELECT CASE WHEN k.kind<>'blob' THEN r.identity::uuid END AS subject,
     CASE WHEN k.kind='blob' THEN r.binding->>'sha256' END AS sha,
     r.read_required AND (r.purpose<>'evaluation' OR s.restricted) AS guarded
   FROM execution_input_resources r
   WHERE k.needed AND r.project_id=:p AND r.set_id=s.set_id AND r.owner_project_id=s.owner_id
     AND r.resource_kind=k.kind AND (s.action OR r.purpose=:reader) OFFSET 0
 ) r WHERE k.kind<>'blob' OR s.blobs OR r.guarded
 GROUP BY s.owner_id,k.kind,r.subject,r.sha,s.check_entries,s.blobs
), linked AS (
 SELECT l.project_id,l.entry_id FROM candidates c
 JOIN semantic_execution_links l ON l.project_id=c.owner_id AND l.runtime_record_id=c.subject
 WHERE c.kind='runtime' AND c.check_entries
 UNION ALL
 SELECT l.project_id,l.entry_id FROM candidates c
 JOIN semantic_execution_links l ON l.project_id=c.owner_id AND l.artifact_revision_id=c.subject
 WHERE c.kind='artifact' AND c.check_entries
)
SELECT ARRAY(SELECT set_id FROM stale ORDER BY set_id) AS stale_sets, NOT (
 EXISTS(SELECT 1 FROM execution_binding_exceptions e
    JOIN execution_unmatched_bindings b USING(project_id,run_id,set_id,purpose,resource_kind,owner_project_id,identity)
    JOIN requested q ON e.set_id=q.set_id
    WHERE e.project_id=:p AND (q.action OR e.purpose=:reader))
 OR EXISTS(SELECT 1 FROM scopes s CROSS JOIN LATERAL (
   SELECT 1 FROM execution_input_resources r
   WHERE r.project_id=:p AND r.set_id=s.set_id AND r.owner_project_id=s.owner_id
     AND r.resource_kind='membership' AND (s.action OR r.purpose=:reader)
     AND (s.role IS NULL OR (r.identity='evaluator' AND (r.purpose<>'evaluation' OR s.restricted)))
   LIMIT 1
 ) missing)
 OR EXISTS(
   SELECT 1 FROM candidates c JOIN invalidations i ON i.project_id=c.owner_id AND i.revision_id=c.subject
   WHERE c.kind='artifact' AND i.category='access'
   UNION ALL
   SELECT 1 FROM candidates c JOIN execution_record_withdrawals w
     ON w.project_id=c.owner_id AND w.record_id=c.subject WHERE c.kind='runtime'
   UNION ALL
   SELECT 1 FROM candidates c JOIN catalog_revocations v
     ON v.publication_id=c.subject WHERE c.kind='catalog'
 )
 OR EXISTS(SELECT 1 FROM linked l JOIN execution_entries e
    ON e.project_id=l.project_id AND e.entry_id=l.entry_id WHERE ({ENTRY_DENIED}))
 OR EXISTS(SELECT 1 FROM candidates b WHERE b.kind='blob' AND (
     (b.blobs AND EXISTS(SELECT 1 FROM blob_access_revocations v
            WHERE v.project_id=b.owner_id AND v.sha256=b.sha OFFSET 0))
    OR (b.guarded AND (
        {{pending_ownership}}
        EXISTS(SELECT 1 FROM evaluator_protected_hashes h
               WHERE h.project_id=b.owner_id AND h.sha256=b.sha OFFSET 0)
        OR EXISTS(SELECT 1 FROM execution_objects e
               WHERE e.project_id=b.owner_id AND e.sha256=b.sha OFFSET 0)))))
) AS allowed
"""


def authorization_for(requested, *, owning=False):
    """Check a bounded SQL relation of (set_id, action).

    Writes in a sibling CTE cannot see each other's inserts. Include hashes
    becoming private in that same publication in the guarded-read decision.
    """
    owned = "(b.owner_id=:p AND b.sha=ANY(CAST(:owned AS text[]))) OR" if owning else ""
    return _TOPOLOGY.format(requested=requested) + _DECISION.format(pending_ownership=owned)


def authorization_sql(count):
    requested = (
        "SELECT CAST(:single_set AS uuid) AS set_id,CAST(:single_action AS boolean) AS action"
        if count == 1
        else "SELECT * FROM unnest(CAST(:sets AS uuid[]),CAST(:actions AS boolean[])) AS q(set_id,action)"
    )
    return authorization_for(requested)


STALE_ROOTS_SQL = (
    _TOPOLOGY.format(requested="SELECT unnest(CAST(:sets AS uuid[])) AS set_id")
    + """
SELECT s.set_id,i.project_id,i.run_id,i.roots FROM stale s
LEFT JOIN execution_input_sets i ON i.project_id=:p AND i.set_id=s.set_id
ORDER BY i.run_id,i.generation
"""
)
