"""Reading retained results must not require a fresh model-use grant."""

import pytest

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import bind, refresh
from podgen.persistence.execution.live import authorize
from podgen.persistence.read_authorization import authorized_read
from tests.support.execution_input_sets import inputs, publish


def test_evaluator_refresh_preserves_generation_denial(repo, scope):
    journal, root, bound, ref, blob = inputs(repo, scope, generation=True)
    receipt = publish(repo, scope[0], root, bound, dict(full="retained result"))
    journal.record(dict(bytes=blob.model_dump(mode="json")))
    # Force the path used by old archives after topology changes.
    with repo.database.transaction() as tx:
        query(tx, "UPDATE projects SET validity_version=validity_version+1 WHERE project_id=:p", p=scope[0])
    refresh(repo, scope[0], bound["set_id"])
    assert journal.read(receipt) == dict(full="retained result")
    with pytest.raises(AccessDenied), repo.database.read_transaction() as tx, authorized_read(repo, tx):
        authorize(repo, tx, scope[0], bound["set_id"], action=True)
    with pytest.raises(AccessDenied):
        bind(repo, scope[0], root["run_id"], [dict(purpose="generation", ref=ref.model_dump(mode="json"))])
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=scope[0], a=repo.actor_id
        )
    with pytest.raises(AccessDenied):
        journal.read(receipt)


def test_new_generation_binding_still_rejects_private_bytes(repo, scope):
    journal, root, _, ref, blob = inputs(repo, scope)
    journal.record(dict(bytes=blob.model_dump(mode="json")))
    with pytest.raises(AccessDenied):
        bind(repo, scope[0], root["run_id"], [dict(purpose="generation", ref=ref.model_dump(mode="json"))])
