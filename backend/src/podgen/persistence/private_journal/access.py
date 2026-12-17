"""Live run/input/entry access. Immutable locators never grant byte access."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one, query
from podgen.persistence.execution.live import authorize_many
from podgen.persistence.project_access import allows_evaluation
from podgen.persistence.read_authorization import authorization_state, checked_node


def run_access(repo, tx, project, run_id, *, write=False):
    role = repo.authorize_project(tx, project, write=write)
    row = checked_node(
        repo,
        tx,
        ("private_run_owner", project, run_id),
        lambda: one(
            tx,
            "SELECT actor_id FROM evaluation_writing_runs WHERE project_id=:p AND run_id=:r",
            p=project,
            r=run_id,
        ),
    )
    if row is None or not allows_evaluation(repo.purpose, role):
        raise AccessDenied()
    if write and row["actor_id"] != repo.actor_id:
        raise AccessDenied()
    return row


def input_sets(repo, tx, project, run_id, requests, *, write=False):
    requests = tuple(requests)
    run_access(repo, tx, project, run_id, write=write)
    state = authorization_state(repo, tx)
    active = (
        state is not None
        and state.transaction is tx
        and state.actor == repo.actor_id
        and state.purpose == repo.purpose
    )
    pending = {
        s
        for s in requests
        if not active or ("private_input_owner", project, run_id, s) not in state.completed
    }
    values = list(pending)
    for offset in range(0, len(values), 64):
        batch = values[offset : offset + 64]
        found = set(
            query(
                tx,
                "SELECT set_id FROM execution_input_sets WHERE project_id=:p AND run_id=:r AND set_id=ANY(CAST(:ids AS uuid[]))",
                p=project,
                r=run_id,
                ids=batch,
            ).scalars()
        )
        if found != set(batch):
            raise AccessDenied()
        for identity in batch:
            checked_node(repo, tx, ("private_input_owner", project, run_id, identity), lambda: True)
    return authorize_many(repo, tx, project, requests)
