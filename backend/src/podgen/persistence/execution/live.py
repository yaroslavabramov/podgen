"""Snapshot-local authorization of prepared inputs. No permission survives I/O."""

from itertools import batched

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.project_access import EVALUATION_ROLES
from podgen.persistence.read_authorization import authorization_state, checked_node

from .live_query import authorization_for

INPUT_BATCH = 64


def authorize(repo, tx, project, last_input_id):
    return authorize_many(repo, tx, project, [last_input_id])


def principal(repo, project):
    return dict(p=project, actor=repo.actor_id, evaluation_roles=list(EVALUATION_ROLES))


def decision(repo, project, requests):
    sql = authorization_for("SELECT unnest(CAST(:bounds AS bigint[])) AS last_input_id")
    if not repo.in_workspace(project):
        sql = f"""SELECT allowed AND EXISTS(
            SELECT FROM project_members WHERE project_id=:p AND actor_id=:actor
        ) AS allowed FROM ({sql}) scoped"""
    return sql, dict(p=project, actor=repo.actor_id, bounds=list(requests))


def check_result(row):
    if not row or not row["allowed"]:
        raise AccessDenied()


def verify_decision(repo, tx, project, requests, row):
    check_result(row)
    for last_input_id in requests:
        checked_node(repo, tx, ("execution_inputs", project, last_input_id), lambda: True)


def authorized_in_snapshot(repo, tx, project, last_input_id):
    state = authorization_state(repo, tx)
    return (
        state is not None
        and state.transaction is tx
        and state.actor == repo.actor_id
        and state.purpose == repo.purpose
        and ("execution_inputs", project, last_input_id) in state.completed
    )


def authorize_many(repo, tx, project, requests):
    pending = {s for s in requests if not authorized_in_snapshot(repo, tx, project, s)}
    for batch in batched(pending, INPUT_BATCH):
        sql, params = decision(repo, project, batch)
        verify_decision(repo, tx, project, batch, one(tx, sql, **params))
    return True
