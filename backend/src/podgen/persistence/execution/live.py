"""Snapshot-local authorization of prepared inputs; no permission survives I/O."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.project_access import EVALUATION_ROLES
from podgen.persistence.read_authorization import authorization_state, checked_node

from .live_query import authorization_sql


class StaleInputs(RuntimeError):
    def __init__(self, project, set_id):
        self.project, self.set_id = project, set_id
        super().__init__("execution_input_expansion_stale")


def authorize(repo, tx, project, set_id, *, action=False):
    return authorize_many(repo, tx, project, [(set_id, action)])


def authorize_many(repo, tx, project, requests):
    """Check each distinct live resource once per bounded metadata batch.

    Purpose is part of the union identity. A public read never borrows evaluator
    privileges, and every requested expansion must be fresh before any grant.
    """
    state = authorization_state(repo, tx)
    active = (
        state is not None
        and state.transaction is tx
        and state.actor == repo.actor_id
        and state.purpose == repo.purpose
    )
    pending = {}
    for set_id, action in requests:
        if type(action) is not bool:
            raise TypeError("execution authorization action must be a boolean")
        key = ("execution_inputs", project, set_id, None if action else repo.purpose)
        if not active or key not in state.completed:
            pending[set_id] = pending.get(set_id, False) or action
    values = list(pending.items())
    for offset in range(0, len(values), 64):
        batch = values[offset : offset + 64]
        row = one(
            tx,
            authorization_sql(len(batch)),
            p=project,
            sets=[s for s, _ in batch],
            actions=[a for _, a in batch],
            single_set=batch[0][0],
            single_action=batch[0][1],
            actor=repo.actor_id,
            reader=repo.purpose,
            evaluation_roles=list(EVALUATION_ROLES),
        )
        if row["stale_set"] is not None:
            raise StaleInputs(project, row["stale_set"])
        if not row["allowed"]:
            raise AccessDenied()
        for set_id, action in batch:
            checked_node(
                repo,
                tx,
                ("execution_inputs", project, set_id, None if action else repo.purpose),
                lambda: True,
            )
            if action:
                checked_node(repo, tx, ("execution_inputs", project, set_id, repo.purpose), lambda: True)
    return True
