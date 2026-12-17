"""A private reply belongs to its record and the sources used at that step."""

from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.execution.inputs import bind
from podgen.persistence.privacy import withdraw_source
from podgen.persistence.private_journal.contracts import Step
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.private_journal.store import save
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_privacy import private_scope as private_scope


def _reply(case, bound, *bodies):
    objects = tuple(prepare(data, case.project) for data in bodies)
    refs = [RuntimeRef(record_kind="tool_execution", record_id=uuid4()) for _ in bodies]
    views = tuple(
        dict(**ref.model_dump(mode="json"), payload=dict(body=obj.reference.model_dump(mode="json")))
        for ref, obj in zip(refs, objects, strict=True)
    )
    save(
        WritingJournal(case.repo, case.project),
        Step(
            run_id=case.run_id,
            attempt_id=uuid4(),
            kind="provider_receipt",
            input_set_id=bound["set_id"],
            views=views,
            objects=objects,
        ),
    )
    return [(ref, obj.reference) for ref, obj in zip(refs, objects, strict=True)]


def test_sibling_record_cannot_read_another_reply(private_scope):
    case = private_scope
    journal = WritingJournal(case.repo, case.project)
    (a, first), (b, second) = _reply(case, case.bound, b"first", b"second")
    assert journal.read_blob(a, first) == b"first"
    assert journal.read_blob(b, second) == b"second"
    with pytest.raises(AccessDenied):
        journal.read_blob(a, second)


def test_withdrawal_only_affects_steps_using_the_source_even_with_identical_replies(private_scope):
    case = private_scope
    journal = WritingJournal(case.repo, case.project)
    (early,) = _reply(case, case.bound, b"same reply")
    source = case.repo.create(
        case.project,
        "Policy",
        dict(policy_kind="data", rules=dict(extra="late source")),
        producer=case.producer,
        operation_id=uuid4(),
    )
    late_bound = bind(
        case.repo,
        case.project,
        case.run_id,
        [dict(purpose="generation", ref=source.ref.model_dump(mode="json"))],
    )
    (late,) = _reply(case, late_bound, b"same reply")
    assert journal.read_blob(*late) == b"same reply"
    withdraw_source(case.repo, case.project, source.ref, reason="withdraw second source")
    with pytest.raises(AccessDenied):
        journal.read_blob(*late)
    assert journal.read_blob(*early) == b"same reply"
    assert case.repo.read_blob(case.project, case.source.ref, case.source_blob)


def test_withdrawal_during_call_preserves_the_reply_but_stops_the_next_call(private_scope):
    from podgen.persistence.database import one

    case = private_scope
    journal = WritingJournal(case.repo, case.project)

    def start():
        save(
            journal,
            Step(
                run_id=case.run_id,
                attempt_id=uuid4(),
                kind="submit_intent",
                input_set_id=case.bound["set_id"],
            ),
        )

    start()
    withdraw_source(case.repo, case.project, case.source.ref, reason="removed during provider call")
    (receipt,) = _reply(case, case.bound, b"already received")
    with case.repo.database.read_transaction() as tx:
        saved = one(
            tx,
            "SELECT body FROM execution_objects WHERE project_id=:p AND storage_key=:key",
            p=case.project,
            key=receipt[1].storage_key,
        )
        assert saved["body"] == b"already received"
    with pytest.raises(AccessDenied):
        journal.read_blob(*receipt)
    with pytest.raises(AccessDenied):
        start()
