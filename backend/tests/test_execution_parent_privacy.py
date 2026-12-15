"""PostgreSQL regressions for persisted execution parents, independent of gateway integration."""

import hashlib
import io
import json
from copy import deepcopy
from uuid import uuid4

import pytest

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import one
from podgen.persistence.dependencies import DependencyLedger
from tests.support.execution_parent_privacy import exchange as exchange


def test_request_alias_withdrawal_before_receipt_rejects_append_with_current_valid_inputs(exchange):
    exchange.withdraw_request_alias()
    receipt_id = uuid4()
    with pytest.raises(AccessDenied):
        exchange.provider_response(record_id=receipt_id)
    with exchange.repo.database.transaction() as tx:
        assert (
            one(
                tx,
                "SELECT 1 FROM runtime_records WHERE project_id=:p AND record_id=:id",
                p=exchange.project,
                id=receipt_id,
            )
            is None
        )


def test_later_alias_withdrawal_closes_receipt_without_own_blobs_and_warm_reads(exchange):
    response, _, data = exchange.provider_response()
    receipt = exchange.event("source_tool_result", data)
    with exchange.repo.database.transaction() as tx:
        assert (
            one(
                tx,
                "SELECT 1 FROM runtime_blob_refs WHERE project_id=:p AND record_id=:id",
                p=exchange.project,
                id=receipt.record_id,
            )
            is None
        )
    with exchange.journal.runtime_graph():
        assert exchange.journal.read(receipt)["data"]["result"] == data["result"]
        exchange.withdraw_request_alias()
        for ref in (exchange.request, response, receipt):
            with pytest.raises(AccessDenied):
                exchange.journal.read(ref)
    with exchange.repo.database.transaction() as tx:
        assert one(
            tx,
            "SELECT 1 FROM execution_record_withdrawals WHERE project_id=:p AND record_id=:id",
            p=exchange.project,
            id=receipt.record_id,
        )


def test_privacy_parent_does_not_grant_its_blob_through_child(exchange):
    _, response_blob, data = exchange.provider_response()
    receipt = exchange.event("source_tool_result", data)
    assert exchange.journal.read(receipt)["data"]["result"] == data["result"]
    assert exchange.journal.read_blob(exchange.request, exchange.request_blob)
    for blob in (exchange.request_blob, response_blob):
        with pytest.raises(AccessDenied):
            exchange.journal.read_blob(receipt, blob)


@pytest.mark.parametrize("warm", [False, True], ids=["cold", "warm"])
def test_generation_only_source_withdrawal_closes_receipt_bytes_and_independent_alias(exchange, warm):
    assert exchange.bound["roots"] == [
        dict(purpose="generation", ref=exchange.source.model_dump(mode="json"))
    ]
    receipt, receipt_blob, _ = exchange.provider_response()
    raw = exchange.journal.read_blob(receipt, receipt_blob)
    alias_blob = exchange.repo.save_blob(exchange.project, io.BytesIO(raw), "text/plain")
    assert alias_blob.sha256 == receipt_blob.sha256
    assert alias_blob.storage_key != receipt_blob.storage_key
    alias = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    exchange.repo.append_runtime(
        exchange.project, alias, dict(blob=alias_blob.model_dump(mode="json")), audience="evaluator"
    )
    with exchange.repo.database.transaction() as tx:
        projected_source = one(
            tx,
            """SELECT binding FROM execution_input_resources
            WHERE project_id=:p AND set_id=:s AND purpose='evaluation'
              AND resource_kind='artifact' AND owner_project_id=:p AND identity=:source
              AND read_required AND privacy_required""",
            p=exchange.project,
            s=exchange.bound["set_id"],
            source=str(exchange.source.revision_id),
        )
        assert projected_source is not None
        assert projected_source["binding"] == exchange.source.model_dump(mode="json")

    with exchange.journal.runtime_graph():
        if warm:
            assert exchange.journal.read(receipt)["event_kind"] == "provider_response"
            assert exchange.journal.read_blob(receipt, receipt_blob) == raw
            assert exchange.repo.read_runtime_blob(exchange.project, alias, alias_blob) == raw
        DependencyLedger(exchange.repo).invalidate(
            exchange.project,
            exchange.source,
            reason="SYNTHETIC generation source withdrawal",
            category="access",
        )
        with exchange.repo.database.transaction() as tx:
            assert (
                one(
                    tx,
                    "SELECT role FROM project_members WHERE project_id=:p AND actor_id=:actor",
                    p=exchange.project,
                    actor=exchange.repo.actor_id,
                )["role"]
                == "owner"
            )
            # Verify real propagation, independently of stale-expansion rejection.
            assert one(
                tx,
                "SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=:sha",
                p=exchange.project,
                sha=receipt_blob.sha256,
            )
        for read, arguments in (
            (exchange.journal.read, (receipt,)),
            (exchange.journal.read_blob, (receipt, receipt_blob)),
            (exchange.repo.get_runtime, (exchange.project, alias)),
            (exchange.repo.read_runtime_blob, (exchange.project, alias, alias_blob)),
        ):
            with pytest.raises(AccessDenied):
                read(*arguments)


def test_same_run_reference_outside_control_path_requires_material_binding(exchange):
    _, _, data = exchange.provider_response()
    exchange.event("source_tool_result", data)  # Positive control uses persisted parents.
    forged = deepcopy(data)
    forged["result"]["unbound_context_ref"] = exchange.request.model_dump(mode="json")
    with pytest.raises(ContractError, match="execution_dependency_not_bound"):
        exchange.event("source_tool_result", forged)


def test_raw_arguments_must_match_projected_hash_from_saved_response(exchange):
    _, _, data = exchange.provider_response()
    data.pop("result")
    exchange.event("source_tool_call", data)
    forged = deepcopy(data)
    forged["raw_arguments"] = '{"source_id":"S2","start":0,"end":20}'
    forged["arguments"] = json.loads(forged["raw_arguments"])
    assert forged["arguments_hash"] != hashlib.sha256(forged["raw_arguments"].encode()).hexdigest()
    with pytest.raises(ContractError, match="execution_control_binding_mismatch"):
        exchange.event("source_tool_call", forged)


def test_equal_token_counts_do_not_make_different_count_identities_interchangeable(exchange):
    native = exchange.owned(b'{"model":"synthetic-model","input":"SYNTHETIC counted request"}')
    configuration = dict(provider="openai", api_family="responses")
    identity = digest(
        dict(
            contract="exact-native-count/1",
            native_request=json.loads(native.body),
            provider=configuration,
        )
    )
    count_data = dict(
        count_contract="exact-native-count/1",
        count_identity=identity,
        native_request_blob=native.reference.model_dump(mode="json"),
        provider_configuration=configuration,
    )
    intent_payload = dict(
        contract="model-invocation-event-v1",
        invocation_id=str(exchange.invocation_id),
        event_kind="source_context_count_intent",
        request_ref=exchange.root_request.model_dump(mode="json"),
        data=count_data,
    )
    intent = exchange.publish(intent_payload, [native])
    receipt = exchange.event(
        "source_context_count",
        dict(count_data, input_tokens=100, count_intent_ref=intent.model_dump(mode="json")),
        owned=exchange.owned(b'{"input_tokens":100}'),
    )
    reuse = dict(count_ref=receipt.model_dump(mode="json"), count_identity=identity, input_tokens=100)
    exchange.event("count_receipt_reused", reuse)
    different_identity = digest(dict(native_request=dict(input="SYNTHETIC different count request")))
    assert different_identity != identity
    with pytest.raises(ContractError, match="execution_control_binding_mismatch"):
        exchange.event("count_receipt_reused", dict(reuse, count_identity=different_identity))
