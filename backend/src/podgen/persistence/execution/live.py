"""Snapshot-local authorization of prepared inputs. No permission survives I/O."""

from itertools import batched

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.project_access import EVALUATION_ROLES
from podgen.persistence.read_authorization import authorization_state, checked_node

from .live_query import authorization_sql

INPUT_BATCH = 64


class StaleInputs(RuntimeError):
    def __init__(self, project, set_ids):
        self.project, self.set_ids = project, tuple(set_ids)
        super().__init__("execution_input_expansion_stale")

    def check_retries(self, attempts, limit):
        for set_id in self.set_ids:
            key = self.project, set_id
            attempts[key] = attempts.get(key, 0) + 1
            if attempts[key] > limit:
                raise self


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
    stale = []
    for batch in batched(pending.items(), INPUT_BATCH):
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
        if row["stale_sets"]:
            stale.extend(row["stale_sets"])
        elif not row["allowed"]:
            raise AccessDenied()
    if stale:
        raise StaleInputs(project, stale)
    for set_id, action in pending.items():
        checked_node(
            repo, tx, ("execution_inputs", project, set_id, None if action else repo.purpose), lambda: True
        )
        if action:
            checked_node(repo, tx, ("execution_inputs", project, set_id, repo.purpose), lambda: True)
    return True
