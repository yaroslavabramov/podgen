"""Match explicit withdrawals to the sources admitted by a run."""

from .entry_denials import ENTRY_DENIED


def authorization_for(requested):
    return f"""
    WITH wanted AS ({requested}), inputs AS MATERIALIZED (
        SELECT s.run_id,max(s.generation) AS generation FROM wanted w
        LEFT JOIN execution_input_sets s ON s.project_id=:p AND s.set_id=w.set_id
        GROUP BY s.run_id
    ), sources AS MATERIALIZED (
        SELECT b.owner_project_id AS project_id,b.resource_kind AS kind,
            CASE WHEN b.resource_kind IN ('artifact','runtime','catalog') THEN b.identity::uuid END AS id,
            CASE WHEN b.resource_kind='blob' THEN b.binding->>'sha256' END AS sha256
        FROM inputs i JOIN writing_bindings b ON b.project_id=:p AND b.run_id=i.run_id
            AND b.generation<=i.generation WHERE b.resource_kind<>'binding'
    )
    SELECT NOT EXISTS (SELECT FROM inputs WHERE run_id IS NULL)
        AND NOT EXISTS (
            SELECT FROM sources s JOIN invalidations v ON v.project_id=s.project_id AND v.revision_id=s.id
                WHERE s.kind='artifact' AND v.category='access'
            UNION ALL
            SELECT FROM sources s JOIN execution_record_withdrawals v
                ON v.project_id=s.project_id AND v.record_id=s.id WHERE s.kind='runtime'
            UNION ALL
            SELECT FROM sources s JOIN catalog_revocations v ON v.publication_id=s.id WHERE s.kind='catalog'
            UNION ALL
            SELECT FROM sources s JOIN blob_access_revocations v USING(project_id,sha256)
            UNION ALL
            SELECT FROM sources s JOIN semantic_execution_links l ON l.project_id=s.project_id
                AND ((s.kind='runtime' AND l.runtime_record_id=s.id) OR
                     (s.kind='artifact' AND l.artifact_revision_id=s.id))
                JOIN execution_entries e ON e.project_id=l.project_id AND e.entry_id=l.entry_id
                WHERE ({ENTRY_DENIED})
        ) AS allowed
    """


def authorization_sql():
    sql = authorization_for("SELECT unnest(CAST(:sets AS uuid[])) AS set_id")
    # Standalone source reads do not have the enclosing journal's project check.
    return f"""SELECT allowed AND EXISTS (
        SELECT FROM project_members WHERE project_id=:p AND actor_id=:actor
    ) AS allowed FROM ({sql}) scoped"""
