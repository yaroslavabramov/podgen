"""Atomic append of an execution entry, its bytes and the next coordinator revision."""

from podgen.domain.dispatch import is_hosted, pending_episode, write_checkpoint
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import json_text, query

from . import transaction_scope
from .contracts import DISPATCH_INTENTS
from .encoding import JSON_COLUMNS
from .objects import catalog

_COLLISION = """EXISTS(SELECT 1 FROM runtime_records
    WHERE project_id=:p AND record_id=ANY(CAST(:e_archive_ids AS uuid[]))) OR
    EXISTS(SELECT 1 FROM execution_entries
    WHERE project_id=:p AND archive_ids && CAST(:e_archive_ids AS uuid[]))"""


def _advance(head, first):
    """Column names come exclusively from next_head, never from a checkpoint payload."""
    fields = dict(head, accounting=json_text(head["accounting"]))
    params = {"h_" + key: value for key, value in fields.items()}
    values = {
        name: ("CAST(:h_accounting AS jsonb)" if name == "accounting" else ":h_" + name) for name in fields
    }
    if first:
        sql = f"""INSERT INTO execution_heads (project_id,run_id,{",".join(values)})
                  SELECT :p,:r,{",".join(values.values())} FROM appended RETURNING revision"""
    else:
        assignments = ",".join(f"{key}={value}" for key, value in values.items())
        sql = f"""UPDATE execution_heads SET {assignments} FROM appended
                  WHERE project_id=:p AND run_id=:r AND revision=:expected RETURNING revision"""
    return sql, params


def _entry(row):
    values = [f"CAST(:e_{key} AS json)" if key in JSON_COLUMNS else f":e_{key}" for key in row]
    # Re-entering an unresolved intent can propose the same entry under
    # today's head. Keep the head unchanged and let locked transition
    # validation report the unknown outcome before the revision check.
    sql = f"""INSERT INTO execution_entries ({",".join(row)})
              SELECT {",".join(values)} FROM admitted
              ON CONFLICT (project_id,entry_id) DO NOTHING RETURNING entry_id"""
    return sql, {"e_" + key: value for key, value in row.items()}


def _episode(repo, project, params):
    fence = pending_episode()
    if fence is None:
        return "", ""
    if (project, repo.actor_id) != (fence.project_id, fence.actor_id):
        raise AccessDenied()
    params["episode_id"] = fence.run_id
    # The hosted dispatcher locks grant, delivery and episode in that order in
    # this very transaction. A concurrent change forces a serialization retry.
    lock = "" if fence.delivery_guarded and is_hosted() else "FOR SHARE OF ep"
    return (
        "ep.epoch AS episode_epoch, ep.desired_state,",
        f"""
        JOIN LATERAL (
            SELECT ep.epoch, ep.desired_state FROM episode_production_runs ep
            WHERE ep.project_id=:p AND ep.run_id=:episode_id AND ep.actor_id=:actor
            {lock}
        ) ep ON true""",
    )


def append(tx, repo, project, command, head, row):
    """Append provisionally. The caller validates the locked facts before commit."""
    scope, params, refs = transaction_scope.selection(repo, project, command, row["charge_operations"])
    status, episode = _episode(repo, project, params)
    entry, values = _entry(row)
    advance, fields = _advance(head, command.expected_revision == 0)
    tables, catalog_result, objects = catalog(project, command.objects.values())
    collision = _COLLISION if row["archive_ids"] else "false"

    def write(ctes="WITH", decision=None, bindings=None):
        # The delivery owns its grant and allowance SQL. The checkpoint owns
        # the write, and never accepts a different project or actor.
        if bindings is not None:
            if any(params[k] != bindings[k] for k in params.keys() & bindings.keys()):
                raise AccessDenied()
            params.update(bindings)
            ctes += ","
        admission = f", (SELECT row_to_json(d) FROM ({decision}) d) AS dispatch" if decision else ""
        return (
            query(
                tx,
                f"""
        {ctes} {scope}, checked AS MATERIALIZED (
            SELECT {status}({collision}) AS collision FROM (VALUES(1)) seed(n)
            {episode}
        ), admitted AS (
            SELECT 1 FROM checked WHERE NOT collision AND EXISTS (
                SELECT FROM basis WHERE COALESCE(revision,0)=:expected AND allowed
                    AND cardinality(stale_sets)=0 AND member_role=ANY(:evaluation_roles)
            ) AND NOT EXISTS (SELECT FROM basis WHERE denied)
        ),
        appended AS ({entry}), advanced AS ({advance})
        {tables}
        SELECT b.*,c.*,(SELECT revision FROM advanced) AS saved_revision,{catalog_result}{admission}
        FROM basis b CROSS JOIN checked c""",
                **params,
                **values,
                **fields,
                **objects,
                expected=command.expected_revision,
            )
            .mappings()
            .all()
        )

    rows = write_checkpoint(tx, write) if command.kind in DISPATCH_INTENTS else write()
    if not rows:
        raise AccessDenied()
    return dict(role=rows[0]["member_role"]), (rows, refs)
