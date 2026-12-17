"""Save the actual writing state and its immutable evidence in one database transaction."""

from sqlalchemy import BigInteger, Integer, Text, column, func, literal_column, select, table, text
from sqlalchemy.dialects.postgresql import ARRAY, JSON, JSONB, UUID, insert
from sqlalchemy.exc import IntegrityError

from podgen.domain.dispatch import is_hosted, pending_episode, record_intent_insert, write_checkpoint
from podgen.domain.errors import AccessDenied, Conflict, RunFailure
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one
from podgen.persistence.project_access import PIN_PROJECT

from . import objects, privacy, semantic, steps, transaction_scope
from .encoding import entry_row

archive = table(
    "execution_entries",
    *(
        column(name, UUID)
        for name in (
            "project_id",
            "run_id",
            "entry_id",
            "operation_id",
            "attempt_id",
            "step_id",
            "input_set_id",
        )
    ),
    column("revision", BigInteger),
    column("step_index", Integer),
    column("checkpoint_kind", Text),
    column("archive_views", JSONB),
    column("archive_payloads", JSON),
    column("archive_ids", ARRAY(UUID)),
    column("owned_objects", JSONB),
    column("owned_hashes", ARRAY(Text)),
    column("parent_entries", ARRAY(UUID)),
)


def _episode(repo, project, params):
    fence = pending_episode()
    if fence is None:
        return "", ""
    if (project, repo.actor_id) != (fence.project_id, fence.actor_id):
        raise AccessDenied()
    params["episode_id"] = fence.run_id
    # The hosted dispatcher locks the delivery and episode in that order in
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


def save(journal, step):
    repo, project = journal.repo, journal.project
    row = entry_row(project, step)
    row["revision"] = (
        select(func.coalesce(func.max(archive.c.revision), 0) + 1)
        .where(archive.c.project_id == project, archive.c.run_id == step.run_id)
        .scalar_subquery()
    )
    writes = [text(PIN_PROJECT).columns(project_id=UUID).cte("pinned")]
    writes.append(insert(archive).values(**row).returning(archive.c.revision).cte("saved"))
    revision = select(writes[-1].c.revision).scalar_subquery()
    writes.extend(statement.cte() for statement in steps.changes(project, step, revision))
    fresh = objects.store(project, step.entry_id, step.objects.values())
    aliases = "ARRAY[]::text[]"
    if fresh is not None:
        writes.append(fresh)
        aliases = f"ARRAY({privacy.ALIASES})"
    scope, params, refs = transaction_scope.selection(repo, project, step)
    status, episode = _episode(repo, project, params)
    params["ids_in_page"] = row["archive_ids"]

    spent = (
        "(SELECT coalesce(sum((amounts->>'cost_microusd')::bigint),0) FROM writing_usage WHERE project_id=:p AND run_id=:r) AS spent,"
        if step.remaining_before_submit is not None
        else ""
    )

    overflow = ""
    if step.kind == "provider_receipt" and (amounts := step.usage.get(step.operation_id)):
        # PostgreSQL sums bigint as numeric. The snapshot excludes the new values.
        overflow = """(SELECT coalesce(sum((amounts->>'input_tokens')::bigint),0)+:incoming_input > 9223372036854775807
           OR coalesce(sum((amounts->>'output_tokens')::bigint),0)+:incoming_output > 9223372036854775807
           FROM writing_usage WHERE project_id=:p AND run_id=:r AND operation_id<>:incoming_op) AS overflow,"""
        params.update(
            incoming_input=amounts["input_tokens"],
            incoming_output=amounts["output_tokens"],
            incoming_op=step.operation_id,
        )

    def acquire(tx):
        def execute(ctes="WITH", decision=None, bindings=None):
            if bindings is not None:
                if any(params[k] != bindings[k] for k in params.keys() & bindings.keys()):
                    raise AccessDenied()
                params.update(bindings)
                ctes += ","
            permission = f",(SELECT row_to_json(d) FROM ({decision}) d) AS dispatch" if decision else ""
            # All CTEs are provisional. A failed dispatch or input check rolls back
            # the state, evidence, exact bytes and usage together.
            checks = (
                text(f"""{ctes} {scope}
                SELECT {status} {spent} {overflow} b.*, saved.revision AS saved_revision, {aliases} AS aliases,
                    EXISTS(SELECT FROM runtime_records WHERE project_id=:p
                       AND record_id=ANY(CAST(:ids_in_page AS uuid[]))) OR
                    EXISTS(SELECT FROM execution_entries WHERE project_id=:p
                       AND archive_ids && CAST(:ids_in_page AS uuid[])) AS collision
                    {permission}
                FROM basis b CROSS JOIN saved {episode}""")
                .columns(member_role=Text)
                .subquery("checks")
            )
            stmt = select(literal_column("checks.*")).select_from(checks).add_cte(*writes)
            return tx.execute(stmt, params).mappings().all()

        rows = write_checkpoint(tx, execute) if step.kind == "submit_intent" else execute()
        if not rows:
            raise AccessDenied()
        return dict(role=rows[0]["member_role"]), rows

    def persist(tx, rows):
        transaction_scope.verify(repo, tx, project, step, rows, refs)
        result = rows[0]
        if step.remaining_before_submit is not None and result["spent"] > step.remaining_before_submit:
            raise RunFailure("run_cost_budget_exceeded", run_id=step.run_id, invocation_id=step.step_id)
        if overflow and result["overflow"]:
            raise RunFailure("run_token_usage_overflow", run_id=step.run_id, invocation_id=step.step_id)
        if result["collision"]:
            raise Conflict("private_archive_reference_already_owned")
        if result["aliases"]:
            # Publishing a private response cannot hide an input of this very run.
            if one(
                tx,
                """SELECT 1 FROM writing_bindings
                WHERE project_id=:p AND owner_project_id=:p AND run_id=:r
                AND resource_kind='blob' AND binding->>'sha256'=ANY(CAST(:aliases AS text[])) LIMIT 1""",
                p=project,
                r=step.run_id,
                aliases=result["aliases"],
            ):
                raise AccessDenied()
            privacy.protect_private_owned(tx, project, step.entry_id, result["aliases"])
        if step.kind == "submit_intent":
            state = (result["episode_epoch"], result["desired_state"]) if status else None
            record_intent_insert(tx, episode_state=state)
        if step.semantic_result:
            return semantic.publish(repo, tx, project, step)

    try:
        output = archive_write(repo, project, persist, acquire=acquire)
    except IntegrityError as exc:
        journal.execution.invalidate()
        if exc.orig.sqlstate == "23505":
            raise Conflict("writing_step_already_saved") from exc
        raise
    journal.execution.committed(step)
    return output
