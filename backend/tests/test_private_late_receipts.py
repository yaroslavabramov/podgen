"""Late financial receipts and passive observations cannot reactivate an old owner."""

import json
from types import SimpleNamespace

import pytest

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.persistence.database import query
from podgen.persistence.private_journal.contracts import operation_id
from podgen.persistence.private_journal.state import head
from podgen.runtime.editorial import model_turns
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.technical_recovery import resume_current
from podgen.runtime.models.contracts import ProviderFault, WireReply
from tests.support.model_step_publication import run, setup


def _reply(body, input_tokens=100, output_tokens=10):
    return WireReply(
        json.dumps(
            dict(
                id=f"resp_{body['metadata'].get('podgen_invocation_id', 'parent')}",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=[],
                usage=dict(input_tokens=input_tokens, output_tokens=output_tokens),
            )
        ).encode()
    )


def _coordinator(row):
    return {
        key: value for key, value in row.items() if key not in ("revision", "last_entry_id", "accounting")
    }


def _case(repo, scope, child_status):
    journal, root, _, _, _, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    body, original = (
        snapshot[0],
        journal.read(RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"])),
    )
    calls = dict(submit=0)

    def lost(body, **options):
        calls["submit"] += 1
        raise ProviderFault("provider_transport_outcome_unknown", ambiguous=True)

    provider = SimpleNamespace(submit=lost)
    gateway = ModelGateway(journal, lambda _: provider)
    with pytest.raises(RunFailure, match="provider_transport_outcome_unknown"):
        run(gateway, root, profile, limits, request_snapshot=(body, original), manifest_snapshot=manifest)
    parent = journal.invocation(root["run_id"], "draft")

    assert parent["status"] == "outcome_unknown"
    child = resume_current(
        journal,
        SimpleNamespace(run_id=parent["run_id"]),
        attempts=[parent],
        gateway=gateway,
        load_profile=lambda *_: profile,
        guard=lambda: None,
    )
    if child_status != "prepared":

        def submit_child(body, **options):
            calls["submit"] += 1
            if child_status == "submitting":
                raise RuntimeError("child acknowledgement lost")
            return _reply(body)

        provider.submit = submit_child
        if child_status == "submitting":
            with pytest.raises(RuntimeError, match="child acknowledgement lost"):
                run(gateway, child, profile, limits, manifest_snapshot=manifest)
        else:
            run(gateway, child, profile, limits, manifest_snapshot=manifest)
        child = journal.invocation(root["run_id"], "draft")
    assert child["status"] == child_status
    return SimpleNamespace(
        journal=journal,
        gateway=gateway,
        parent=parent,
        child=child,
        body=body,
        calls=calls,
    )


def test_received_responses_remain_ordered_without_resubmitting(repo, scope):

    journal, root, _, _, _, _, manifest, profile, limits, _ = setup(repo, scope)
    calls = dict(submit=0)

    def submit(body, **options):
        calls["submit"] += 1
        return _reply(body)

    provider = SimpleNamespace(submit=submit)
    gateway = ModelGateway(journal, lambda _: provider)
    run(gateway, root, profile, limits, manifest_snapshot=manifest)
    parent = journal.invocation(root["run_id"], "draft")
    body = journal.request(parent)
    for index in (1, 2):
        journal.event(parent, "active_probe", data=dict(index=index))
        gateway._archive_reply(parent, _reply(body, 100 - index, 10), body)

    assert calls == dict(submit=1)
    with repo.database.read_transaction() as tx:
        observations = list(
            query(
                tx,
                """SELECT revision FROM execution_entries
                WHERE project_id=:p AND run_id=:r AND checkpoint_kind='provider_receipt'
                ORDER BY revision""",
                p=scope[0],
                r=root["run_id"],
            ).scalars()
        )
    assert len(set(observations)) == 3


@pytest.mark.parametrize("child_status", ["prepared", "submitting", "response_completed"])
def test_late_parent_receipts_settle_exact_charge_and_preserve_child(repo, scope, child_status):
    case = _case(repo, scope, child_status)
    journal, parent = case.journal, case.parent
    before = head(repo, scope[0], parent["run_id"])
    calls = dict(case.calls)
    child_cost = 100 if child_status == "response_completed" else 0
    child_output = 10 if child_status == "response_completed" else 0
    for index, (input_tokens, output_tokens) in enumerate(((90, 7), (95, 8))):
        case.gateway._archive_reply(parent, _reply(case.body, input_tokens, output_tokens), case.body)
        current = head(repo, scope[0], parent["run_id"])
        assert _coordinator(current) == _coordinator(before)
        assert current["accounting"]["input_tokens"] == input_tokens + child_cost
        assert current["accounting"]["output_tokens"] == output_tokens + child_output
        assert current["accounting"]["uncertain_calls"] == (child_status == "submitting")
        assert current["accounting"]["output_reserved"] == (1000 if child_status == "submitting" else 0)
        assert current["accounting"]["generation_calls"] == calls["submit"]
        # An intervening empty observation must not reset the parent's receipt
        # sequence to the child's observation number, nor steal its coordinator.
        journal.event(parent, "late_parent_probe", data=dict(index=index))
        assert _coordinator(head(repo, scope[0], parent["run_id"])) == _coordinator(before)
    assert case.calls == calls
    fresh = WritingJournal(repo, scope[0])
    rows = fresh.attempts(parent["run_id"], "draft")
    assert rows[-1] == case.child
    assert rows[0]["status"] == "outcome_unknown" and rows[0]["provider_response_id"] is None
    assert rows[0]["input_tokens"] == 95 and rows[0]["output_tokens"] == 8
    assert rows[-1]["parent_invocation_id"] == rows[0]["invocation_id"]
    operation = operation_id(parent["invocation_id"], "submit")
    with repo.database.read_transaction() as tx:
        receipts = list(
            query(
                tx,
                """SELECT revision,event_kind FROM execution_entries JOIN writing_records USING(project_id,entry_id)
                WHERE project_id=:p AND run_id=:r AND operation_id=:op
                  AND checkpoint_kind='provider_receipt' AND position=0 ORDER BY revision""",
                p=scope[0],
                r=parent["run_id"],
                op=operation,
            ).mappings()
        )
        charge = query(
            tx,
            "SELECT amounts FROM writing_usage WHERE project_id=:p AND run_id=:r AND operation_id=:op",
            p=scope[0],
            r=parent["run_id"],
            op=operation,
        ).scalar_one()
    assert len(receipts) == 2
    assert all(row["event_kind"] == "provider_response" for row in receipts)
    assert charge == dict(generation_calls=1, input_tokens=95, output_tokens=8, cached_input_tokens=0)


def test_late_parent_overflow_preserves_child_and_raw_receipt(repo, scope):
    case = _case(repo, scope, "response_completed")
    before = head(repo, scope[0], case.parent["run_id"])
    reply = _reply(case.body, 90, 2**63 - 1)
    with pytest.raises(RunFailure, match="run_token_usage_overflow"):
        case.gateway._archive_reply(case.parent, reply, case.body)
    after = head(repo, scope[0], case.parent["run_id"])
    assert _coordinator(after) == _coordinator(before)
    assert after["accounting"] == before["accounting"]
    fresh = WritingJournal(repo, scope[0])
    assert fresh.invocation(case.parent["run_id"], "draft") == case.child
    events = fresh.events(case.parent)
    ref = RuntimeRef(record_kind="tool_execution", record_id=events[-1]["record_id"])
    record = fresh.read(ref)
    assert record["event_kind"] == "provider_response"
    assert fresh.read_blob(ref, BlobRef.model_validate(record["response_blob"])) == reply.body


@pytest.mark.parametrize("status", ["failed", "validation_failed", "outcome_unknown"])
def test_empty_physical_observation_preserves_warm_and_cold_status(repo, scope, status):
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, history = setup(repo, scope)

    def lost(body, **options):
        raise RuntimeError("lost acknowledgement")

    provider = SimpleNamespace(submit=lost)
    with pytest.raises(RuntimeError, match="lost acknowledgement"):
        run(
            ModelGateway(tj, lambda _: provider),
            turn,
            profile,
            limits,
            prepared_phase=phase,
            request_snapshot=snapshot,
            manifest_snapshot=manifest,
        )
    turn = dict(turn, **model_turns.rows(journal, root)[0])
    turn = tj.transition(turn, status)
    before = head(repo, scope[0], root["run_id"])
    phase = tj.publication(turn)
    ref = phase.event("probe_empty", history=history)
    row = phase.commit()
    assert row["status"] == status
    assert _coordinator(head(repo, scope[0], root["run_id"])) == _coordinator(before)
    fresh = WritingJournal(repo, scope[0])
    restored = fresh.invocation(root["run_id"], "draft")
    assert restored["status"] == status
    assert model_turns.rows(fresh, restored)[0]["status"] == status
    with repo.database.read_transaction() as tx:
        saved = (
            query(
                tx,
                "SELECT checkpoint_kind FROM execution_entries JOIN writing_records USING(project_id,entry_id) WHERE project_id=:p AND record_id=:id",
                p=scope[0],
                id=ref.record_id,
            )
            .mappings()
            .one()
        )
    assert saved["checkpoint_kind"] == "observation"


@pytest.mark.parametrize("delivered_late", [False, True])
def test_recovery_points_to_one_completed_reply_after_reopening(repo, scope, delivered_late):
    from tests.support.source_tool_runtime import final

    journal, root, _, _, _, _, manifest, profile, limits, _ = setup(repo, scope)
    body = journal.request(root)
    first = dict(id="resp_recovered", model=body["model"], metadata=body["metadata"], status="in_progress")
    completed = WireReply(
        json.dumps(
            dict(first, status="completed", output=[final()], usage=dict(input_tokens=75, output_tokens=9))
        ).encode()
    )
    reads = []

    def retrieve(identity):
        reads.append(identity)
        return completed

    provider = SimpleNamespace(
        submit=lambda *a, **kw: WireReply(json.dumps(first).encode()), retrieve=retrieve
    )
    gateway = ModelGateway(journal, lambda _: provider)
    with pytest.raises(RunFailure, match="response_not_retrievable"):
        run(gateway, root, profile, limits, manifest_snapshot=manifest)
    current = journal.invocation(root["run_id"], root["stage"])
    if delivered_late:
        gateway._archive_reply(current, completed, body)
        current = journal.invocation(root["run_id"], root["stage"])
    recovered = resume_current(
        journal,
        SimpleNamespace(run_id=root["run_id"]),
        attempts=[current],
        gateway=gateway,
        load_profile=lambda *_: profile,
        guard=lambda: None,
    )
    fresh = WritingJournal(repo, scope[0])
    saved = fresh.invocation(root["run_id"], root["stage"])
    assert saved["status"] == recovered["status"] == "response_completed"
    assert fresh.last_response(saved) == completed.body
    assert saved["input_tokens"] == 75 and saved["output_tokens"] == 9
    assert reads == ([] if delivered_late else ["resp_recovered"])
    assert sum(e["event_kind"] == "provider_response" for e in fresh.events(saved)) == 2
