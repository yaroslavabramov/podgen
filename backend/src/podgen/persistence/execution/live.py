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


def principal(repo, project):
    return dict(p=project, actor=repo.actor_id, reader=repo.purpose, evaluation_roles=list(EVALUATION_ROLES))


def decision(repo, project, requests):
    """Embed a bounded set of authorization checks in the statement doing the work."""
    batch = tuple(requests)
    if not 1 <= len(batch) <= INPUT_BATCH:
        raise ValueError("invalid_authorization_batch_size")
    if any(type(action) is not bool for _, action in batch):
        raise TypeError("execution authorization action must be a boolean")
    params = principal(repo, project)
    if len(batch) == 1:
        params.update(single_set=batch[0][0], single_action=batch[0][1])
    else:
        params.update(sets=[s for s, _ in batch], actions=[a for _, a in batch])
    return authorization_sql(len(batch)), params


def check_result(project, row):
    if row is None:
        raise AccessDenied()
    if row["stale_sets"]:
        raise StaleInputs(project, row["stale_sets"])
    if not row["allowed"]:
        raise AccessDenied()


def _remember(repo, tx, project, requests):
    for set_id, action in requests:
        checked_node(
            repo, tx, ("execution_inputs", project, set_id, None if action else repo.purpose), lambda: True
        )
        if action:
            checked_node(repo, tx, ("execution_inputs", project, set_id, repo.purpose), lambda: True)


def verify_decision(repo, tx, project, requests, row):
    """Use only the decision returned by this statement in the active read snapshot."""
    check_result(project, row)
    _remember(repo, tx, project, requests)


def authorized_in_snapshot(repo, tx, project, set_id, *, action=False):
    if type(action) is not bool:
        raise TypeError("execution authorization action must be a boolean")
    state = authorization_state(repo, tx)
    return (
        state is not None
        and state.transaction is tx
        and state.actor == repo.actor_id
        and state.purpose == repo.purpose
        and ("execution_inputs", project, set_id, None if action else repo.purpose) in state.completed
    )


def authorize_many(repo, tx, project, requests):
    """Check each distinct live resource once per bounded metadata batch.

    Purpose is part of the union identity. A public read never borrows evaluator
    privileges, and every requested expansion must be fresh before any grant.
    """
    pending = {}
    for set_id, action in requests:
        if not authorized_in_snapshot(repo, tx, project, set_id, action=action):
            pending[set_id] = pending.get(set_id, False) or action
    stale = []
    for batch in batched(pending.items(), INPUT_BATCH):
        sql, params = decision(repo, project, batch)
        try:
            check_result(project, one(tx, sql, **params))
        except StaleInputs as error:
            stale.extend(error.set_ids)
    if stale:
        raise StaleInputs(project, stale)
    _remember(repo, tx, project, pending.items())
    return True
