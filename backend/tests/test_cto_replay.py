from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied, Conflict
from podgen.episodes.branches import EditorialBranches
from podgen.persistence.database import one, query
from podgen.persistence.privacy import withdraw_source
from tests.factories import Factory


def test_integrate_lost_ack_replays_once_but_not_different_payload_or_epoch(repo, scope, producer):
    f = Factory(repo, *scope, producer).setup()
    decision = f.decision()
    state = f.state.payload | {"current_decision_refs": [decision.ref.model_dump(mode="json")]}
    branches = EditorialBranches(repo)
    operation = uuid4()

    def integrate(payload=state):
        return branches.integrate(
            f.project,
            f.episode,
            f.branch_id,
            f.state.ref,
            0,
            decision.ref,
            payload,
            producer=producer,
            operation_id=operation,
        )

    first, event = integrate()
    assert integrate() == (first, event)
    with repo.database.transaction() as tx:
        assert (
            one(tx, "SELECT count(*) AS n FROM integration_events WHERE project_id=:p", p=f.project)["n"] == 1
        )
    with pytest.raises(Conflict, match="operation_id_reused_with_different_input"):
        integrate(state | {"working_answer": "Different payload"})
    with repo.database.transaction() as tx:
        query(
            tx,
            "UPDATE branch_heads SET generation_epoch=1 WHERE project_id=:p AND branch_id=:b",
            p=f.project,
            b=f.branch_id,
        )
    with pytest.raises(Conflict, match="epoch_conflict"):
        integrate()


def test_integrate_replay_rechecks_access(repo, scope, producer):
    f = Factory(repo, *scope, producer).setup()
    source, _ = f.source()
    decision = f.make("EditorialDecision", f.decision().payload, input_refs=[source.ref])
    state = f.state.payload | {"current_decision_refs": [decision.ref.model_dump(mode="json")]}
    branches = EditorialBranches(repo)
    operation = uuid4()

    def run():
        return branches.integrate(
            f.project,
            f.episode,
            f.branch_id,
            f.state.ref,
            0,
            decision.ref,
            state,
            producer=producer,
            operation_id=operation,
        )

    run()
    withdraw_source(repo, f.project, source.ref, reason="SYNTHETIC privacy")
    with pytest.raises(AccessDenied):
        run()
