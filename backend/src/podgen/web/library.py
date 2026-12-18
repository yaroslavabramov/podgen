"""Episode library. Choose predicates before PostgreSQL prepares a reusable query."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query

_ACTIVE = "(coalesce(j.status IN ('queued','running'),false){cli_active})"
_NEEDS = f"""NOT {_ACTIVE} AND NOT coalesce(w.archived,false) AND r.status<>'accepted' AND
    coalesce(r.progress->'shortfall' IS NOT NULL OR (r.status='assembled' AND r.progress->'audio_verification'->>'contract'='episode-audio-verification/3')
        OR j.status IN ('failed','interrupted'),false)"""
_CATEGORIES = {
    "all": "",
    "archived": "",
    "accepted": "r.status='accepted'",
    "live": f"{_ACTIVE} AND r.status<>'accepted'",
    "stopped": f"NOT {_ACTIVE} AND r.status NOT IN ('accepted','assembled','prepared')",
    "needs": _NEEDS,
}
_CURSOR = """(r.created_at,r.run_id)<(
    SELECT cr.created_at,cr.run_id FROM episode_production_runs cr
    WHERE cr.project_id=:p AND cr.actor_id=:a AND cr.run_id=CAST(:before AS uuid))"""

_CLI_RUNNERS = """
LEFT JOIN (
    SELECT DISTINCT (classid::bigint << 32) | objid::bigint AS key
    FROM pg_locks
    WHERE locktype='advisory' AND granted AND objsubid=1
      AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
) runner ON runner.key=hashtextextended(
    'episode-production:' || r.project_id::text || ':' || r.run_id::text,0)
"""

_SUMMARY = f"""
SELECT r.run_id,r.revision,r.status,r.phase,r.desired_state,
    r.configuration->>'topic' topic,r.configuration->>'output_language' language,
    r.configuration->>'format' format,r.configuration->>'target_seconds' target_seconds,
    r.created_at,r.updated_at,r.progress->>'error_code' error_code,
    r.progress->'audio_acceptance' acceptance,
    coalesce(r.progress->'audio_verification'->>'contract'='episode-audio-verification/3',false) verified_audio,
    w.show_id,w.show_revision,coalesce(w.archived,false) archived,
    j.command_id,j.operation,j.status command_status,j.error_code command_error,
    {_NEEDS} needs_attention,
    {_ACTIVE} active{{detail}}
FROM episode_production_runs r LEFT JOIN web_episodes w USING(project_id,run_id)
LEFT JOIN LATERAL (
    SELECT command_id,operation,status,error_code,payload FROM web_commands c
    WHERE c.project_id=r.project_id AND c.run_id=r.run_id AND c.actor_id=:a
    ORDER BY c.created_at DESC,c.command_id DESC LIMIT 1
) j ON true
{{runners}}
WHERE r.project_id=:p AND r.actor_id=:a
"""


_DETAIL = """,
    r.progress->'shortfall' AS shortfall,
    CASE WHEN j.operation='repair' THEN j.payload->'candidate_ids' END AS command_candidate_ids"""


def statement(*, local=False, identity=None, before=None, show=None, category="all", search=""):
    # A nullable OR around each key can make a generic plan visit every episode
    # and resolve its latest command before applying the limit. Only SQL fragments
    # from this module enter the text. Every input remains a bound value.
    conditions = []
    if identity is not None:
        conditions.append("r.run_id=:identity")
    else:
        conditions.append("w.archived" if category == "archived" else "NOT coalesce(w.archived,false)")
        if predicate := _CATEGORIES[category]:
            conditions.append(predicate)
    if before is not None:
        conditions.append(_CURSOR)
    if show is not None:
        conditions.append("w.show_id=:show")
    if search:
        conditions.append("strpos(lower(r.configuration->>'topic'),lower(:search))>0")
    return (
        _SUMMARY + " AND " + " AND ".join(conditions) + " ORDER BY r.created_at DESC,r.run_id DESC LIMIT :lim"
    ).format(
        detail=_DETAIL if identity is not None else "",
        runners=_CLI_RUNNERS if local else "",
        cli_active=" OR runner.key IS NOT NULL" if local else "",
    )


def page(tx, project, actor, *, limit, **filters):
    sql = statement(**filters)
    rows = query(tx, sql, p=project, a=actor, lim=limit, **filters).mappings()
    return [dict(row) for row in rows]


def shows(tx, project, actor):
    rows = query(
        tx,
        """SELECT s.show_id id,s.revision,r.payload FROM web_shows s
      JOIN web_show_revisions r USING(project_id,show_id,revision)
      WHERE s.project_id=:p AND s.actor_id=:a ORDER BY s.updated_at DESC LIMIT 200""",
        p=project,
        a=actor,
    ).mappings()
    return [dict(row["payload"], id=str(row["id"]), revision=row["revision"]) for row in rows]


def history(tx, project, actor, identity, before):
    # Preserve the distinction between an empty page and an inaccessible run.
    rows = (
        query(
            tx,
            """SELECT page.* FROM episode_production_runs r
        LEFT JOIN LATERAL (
            SELECT revision,created_at,milestone FROM episode_milestones
            WHERE project_id=r.project_id AND run_id=r.run_id AND revision<:before
            ORDER BY revision DESC LIMIT 100
        ) page ON true
        WHERE r.project_id=:p AND r.run_id=:r AND r.actor_id=:actor
        ORDER BY page.revision DESC""",
            p=project,
            r=identity,
            actor=actor,
            before=before,
        )
        .mappings()
        .all()
    )
    if not rows:
        raise AccessDenied()
    return [dict(row) for row in rows if row["revision"] is not None]
