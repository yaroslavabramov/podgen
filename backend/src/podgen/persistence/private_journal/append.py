"""Atomic append of an execution entry, its bytes and the next coordinator revision."""

from podgen.domain.dispatch import is_hosted, pending_episode
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import json_text, one
from podgen.persistence.execution import live
from podgen.persistence.execution.live_query import authorization_for
from podgen.persistence.object_versions import retired
from podgen.persistence.project_access import LOCK_MEMBER, allows_evaluation

from . import bindings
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
    sql = f"""INSERT INTO execution_entries ({",".join(row)})
              SELECT {",".join(values)} FROM admitted RETURNING entry_id"""
    return sql, {"e_" + key: value for key, value in row.items()}


def _access(repo, project, command, basis, uploaded):
    if not uploaded:
        # The read and write belong to this same repeatable-read transaction.
        # No new bytes were staged. Reused slots already have owners.
        return "SELECT true AS allowed, ARRAY[]::uuid[] AS stale_sets, false AS denied", live.principal(
            repo, project
        )
    requested = """SELECT CAST(:input_set AS uuid) AS set_id, CAST(:action AS boolean) AS action"""
    params = live.principal(repo, project)
    older = [s for s, _ in basis.sets(command) if s != command.input_set_id]
    if older:
        requested += " UNION ALL SELECT unnest(CAST(:older AS uuid[])),false"
        params["older"] = older
    params.update(
        input_set=command.input_set_id,
        action=command.action,
        parents=list(command.parents),
        parent_hashes=sorted({h for parent in basis.parents.values() for h in parent["owned_hashes"]}),
    )
    return (
        f"""SELECT a.*,
      EXISTS(SELECT 1 FROM execution_entry_denials
             WHERE project_id=:p AND entry_id=ANY(CAST(:parents AS uuid[]))) OR
      EXISTS(SELECT 1 FROM blob_access_revocations
             WHERE project_id=:p AND sha256=ANY(CAST(:owned AS text[]) || CAST(:parent_hashes AS text[])))
        AS denied FROM ({authorization_for(requested, owning=True)}) a""",
        params,
    )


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


def append(tx, repo, project, publication, *, uploaded, versions):
    """The fence serializes grants and privacy. The head fences all charge and parent facts."""
    command = publication.command
    row = publication.row
    access, params = _access(repo, project, command, publication.basis, uploaded)
    status, episode = _episode(repo, project, params)
    entry, values = _entry(row)
    advance, fields = _advance(publication.head, command.expected_revision == 0)
    tables, catalog_result, objects = catalog(
        list(dict.fromkeys(o.reference for o in command.objects.values()))
    )
    retirement, version_params = retired(versions)
    sources = bindings.selection(publication.basis.sources, command, params) if uploaded else "NULL"
    collision = _COLLISION if row["archive_ids"] else "false"
    result = one(
        tx,
        f"""
        WITH {LOCK_MEMBER},
        access_check AS MATERIALIZED ({access}),
        checked AS MATERIALIZED (
            SELECT {status}m.role,COALESCE(h.revision,0) AS current_revision,a.*,({collision}) AS collision
            FROM member m JOIN evaluation_writing_runs r ON r.project_id=:p
            LEFT JOIN execution_heads h ON h.project_id=r.project_id AND h.run_id=r.run_id
            {episode}
            CROSS JOIN access_check a
            WHERE r.run_id=:r AND r.actor_id=:actor AND m.role=ANY(:evaluation_roles)
            FOR UPDATE OF r
        ), admitted AS (
            SELECT 1 FROM checked WHERE current_revision=:expected AND NOT collision
              AND NOT denied AND allowed AND cardinality(stale_sets)=0
        ), appended AS ({entry}), advanced AS ({advance})
        {tables}
        SELECT c.*,{sources} AS sources,{retirement} AS retired,(SELECT revision FROM advanced) AS saved_revision,{catalog_result}
        FROM checked c""",
        **params,
        **values,
        **fields,
        **objects,
        **version_params,
        r=command.run_id,
        expected=command.expected_revision,
        owned=row["owned_hashes"],
    )
    if result is None or result["denied"] or not allows_evaluation(repo.purpose, result["role"]):
        raise AccessDenied()
    live.check_result(project, result)
    if uploaded:
        bindings.validate(tx, project, command, publication.basis.sources, result["sources"])
    if result["current_revision"] == command.expected_revision:
        if result["collision"]:
            raise Conflict("private_archive_reference_already_owned")
        if result["retired"]:
            raise Conflict("storage_version_retired")
        if result["mismatch"]:
            raise Conflict("private_object_reused_with_different_identity")
        if result["saved_revision"] != publication.head["revision"]:
            raise Conflict("private_checkpoint_revision_conflict")
    return result
