"""Direct PostgreSQL writes for a role, an optional physical turn and their usage."""

from sqlalchemy import BigInteger, Integer, Text, case, column, literal, table, update
from sqlalchemy.dialects.postgresql import JSONB, UUID, insert

from .encoding import archive_value


def _scope():
    return column("project_id", UUID), column("run_id", UUID)


def _state():
    return column("descriptor", JSONB), column("revision", BigInteger)


roles = table(
    "execution_attempt_states", *_scope(), column("attempt_id", UUID), column("stage", Text), *_state()
)
turns = table(
    "execution_step_states",
    *_scope(),
    column("attempt_id", UUID),
    column("step_id", UUID),
    column("step_index", Integer),
    *_state(),
)
usage = table("writing_usage", *_scope(), column("operation_id", UUID), column("amounts", JSONB))


def archive_json(value):
    return literal(archive_value(value), type_=JSONB)


def _patch(target, key, revision, values):
    changed = target.c.descriptor.concat(archive_value(values))
    return (
        update(target)
        .where(*(target.c[k] == v for k, v in key.items()))
        .where(target.c.descriptor != changed)
        .values(descriptor=changed, revision=revision)
        .returning(target.c.attempt_id)
    )


def changes(project, step, revision):
    scope = dict(project_id=project, run_id=step.run_id)
    attempt = dict(scope, attempt_id=step.attempt_id)
    change = step.state
    if header := step.attempt:
        yield (
            insert(roles)
            .values(**attempt, stage=header["stage"], descriptor=archive_value(header), revision=revision)
            .returning(roles.c.attempt_id)
        )
    elif step.step_index is None:
        if change:
            if step.kind == "provider_receipt":
                # Settling an older call cannot reopen a replaced or completed role.
                locked = roles.c.descriptor["status"].astext.in_(
                    ("outcome_unknown", "completed", "failed", "validation_failed")
                )
                totals = {k: v for k, v in change.items() if k in ("input_tokens", "output_tokens")}
                pending = dict(totals)
                if change.get("status") == "response_completed":
                    pending["response_record_id"] = change["response_record_id"]
                yield (
                    update(roles)
                    .where(*(roles.c[k] == v for k, v in attempt.items()))
                    .values(
                        descriptor=roles.c.descriptor.concat(
                            case(
                                (
                                    roles.c.descriptor["status"].astext == "outcome_unknown",
                                    archive_json(pending),
                                ),
                                (locked, archive_json(totals)),
                                else_=archive_json(change),
                            )
                        ),
                        revision=case((locked, roles.c.revision), else_=revision),
                    )
                    .returning(roles.c.attempt_id)
                )
            else:
                yield _patch(roles, attempt, revision, change)
    else:
        key = dict(attempt, step_id=step.step_id)
        if turn := step.physical:
            yield (
                insert(turns)
                .values(
                    **key,
                    step_index=step.step_index,
                    descriptor=archive_value(turn | change),
                    revision=revision,
                )
                .on_conflict_do_update(
                    index_elements=[turns.c.project_id, turns.c.run_id, turns.c.attempt_id, turns.c.step_id],
                    set_=dict(descriptor=archive_value(turn | change), revision=revision),
                    where=turns.c.descriptor["status"].astext == "prepared",
                )
                .returning(turns.c.attempt_id)
            )
        elif change:
            yield _patch(turns, key, revision, change)
        if status := change.get("status"):
            role_status = (
                status if status in ("failed", "validation_failed", "outcome_unknown") else "tool_running"
            )
            yield _patch(roles, attempt, revision, dict(status=role_status)).where(
                roles.c.descriptor["status"].astext != "completed"
            )

    if step.usage:
        statement = insert(usage).values(
            [dict(scope, operation_id=k, amounts=v) for k, v in step.usage.items()]
        )
        yield statement.on_conflict_do_update(
            index_elements=[usage.c.project_id, usage.c.run_id, usage.c.operation_id],
            set_={"amounts": statement.excluded.amounts},
            where=~(
                usage.c.amounts.has_key("cost_microusd")
                & statement.excluded.amounts.has_key("output_tokens")
                & ~statement.excluded.amounts.has_key("cost_microusd")
            ),
        ).returning(usage.c.operation_id)
