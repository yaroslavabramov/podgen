"""Shared execution parent privacy test inputs and helpers."""

import hashlib
import io
import json
from uuid import uuid4, uuid5

import pytest

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one, query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution.inputs import bind, refresh
from podgen.persistence.execution.live import authorize
from podgen.persistence.read_authorization import authorized_read
from podgen.runtime.evaluation.journal import EvaluationJournal
from tests.factories import Factory
from tests.support.legacy_execution.objects import OwnedBlob
from tests.support.legacy_execution.store import append


class SavedExchange:
    def __init__(self, repo, project, run_id, bound):
        self.repo, self.project, self.run_id, self.bound = repo, project, run_id, bound
        self.journal = EvaluationJournal(repo, project)

    def owned(self, body):
        blob = self.repo.save_blob(self.project, io.BytesIO(body), "application/json")
        return OwnedBlob(blob, body)

    def publish(self, payload, owned=(), *, record_id=None):
        ref = RuntimeRef(record_kind="tool_execution", record_id=record_id or uuid4())

        def write(tx):
            append(
                self.repo,
                tx,
                self.project,
                self.run_id,
                self.bound["set_id"],
                [(ref, payload, False)],
                owned,
            )
            if payload.get("contract") == "model-invocation-event-v1":
                query(
                    tx,
                    """INSERT INTO evaluation_invocation_events
                    (project_id,invocation_id,event_id,record_id,event_kind,source_turn_index)
                    VALUES(:p,:i,:event,:record,:kind,:turn)""",
                    p=self.project,
                    i=self.invocation_id,
                    event=uuid4(),
                    record=ref.record_id,
                    kind=payload["event_kind"],
                    turn=payload.get("data", {}).get("source_turn_index"),
                )

        archive_write(self.repo, self.project, write)
        return ref

    def event(self, kind, data=None, *, owned=None, record_id=None):
        payload = dict(
            contract="model-invocation-event-v1",
            invocation_id=str(self.invocation_id),
            event_kind=kind,
            request_ref=self.root_request.model_dump(mode="json"),
            data=dict(
                data or {},
                source_turn_index=0,
                source_turn_id=str(self.physical_id),
                turn_request_ref=self.request.model_dump(mode="json"),
            ),
        )
        if owned is not None:
            payload.update(
                response_blob=owned.reference.model_dump(mode="json"),
                provider_http_status=200,
            )
        return self.publish(payload, [owned] if owned is not None else [], record_id=record_id)

    def provider_response(self, *, owned=None, record_id=None):
        raw_arguments = '{"source_id":"S1","start":0,"end":20}'
        call = dict(
            type="function_call",
            call_id="call_synthetic_read",
            name="read_source",
            arguments=raw_arguments,
            status="completed",
        )
        if owned is None:
            owned = self.owned(
                json.dumps(
                    dict(
                        id="resp_synthetic",
                        model="synthetic-model",
                        metadata=dict(podgen_invocation_id=str(self.physical_id)),
                        status="completed",
                        output=[call],
                        usage=dict(input_tokens=100, output_tokens=10),
                    )
                ).encode()
            )
        response = self.event("provider_response", owned=owned, record_id=record_id)
        # Project the actual saved provider call, rather than inventing a pending parent.
        saved_call = json.loads(owned.body)["output"][0]
        with self.repo.database.transaction() as tx:
            query(
                tx,
                """INSERT INTO execution_provider_calls
                (project_id,run_id,response_record_id,physical_invocation_id,request_record_id,
                 call_id,arguments_hash,tool_name)
                VALUES(:p,:r,:response,:physical,:request,:call,:hash,:name)""",
                p=self.project,
                r=self.run_id,
                response=response.record_id,
                physical=self.physical_id,
                request=self.request.record_id,
                call=saved_call["call_id"],
                hash=hashlib.sha256(saved_call["arguments"].encode()).hexdigest(),
                name=saved_call["name"],
            )
        return (
            response,
            owned.reference,
            dict(
                turn_index=0,
                call_index=0,
                read_id="E1",
                call_id=saved_call["call_id"],
                name=saved_call["name"],
                raw_arguments=saved_call["arguments"],
                arguments=json.loads(saved_call["arguments"]),
                arguments_hash=hashlib.sha256(saved_call["arguments"].encode()).hexdigest(),
                provider_response_ref=response.model_dump(mode="json"),
                result=dict(text="SYNTHETIC complete saved tool result"),
            ),
        )

    def refresh_valid_inputs(self):
        refresh(self.repo, self.project, self.bound["set_id"])
        with self.repo.database.read_transaction() as tx, authorized_read(self.repo, tx):
            assert authorize(self.repo, tx, self.project, self.bound["set_id"], action=True)
            # The independent request-body alias is intentionally outside the input set.
            assert (
                one(
                    tx,
                    """SELECT 1 FROM execution_input_resources
                WHERE project_id=:p AND set_id=:s AND resource_kind='blob'
                  AND binding->>'sha256'=:sha""",
                    p=self.project,
                    s=self.bound["set_id"],
                    sha=self.request_blob.sha256,
                )
                is None
            )

    def withdraw_request_alias(self):
        event = DependencyLedger(self.repo).invalidate(
            self.project, self.alias, reason="SYNTHETIC request SHA alias withdrawal", category="access"
        )
        self.refresh_valid_inputs()
        with self.repo.database.transaction() as tx:
            assert one(
                tx,
                "SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=:sha",
                p=self.project,
                sha=self.request_blob.sha256,
            )
        return event


@pytest.fixture
def exchange(repo, scope, producer):
    project, episode = scope
    factory = Factory(repo, project, episode, producer)
    policy = factory.make("Policy", dict(policy_kind="data", rules=dict(synthetic=True)))
    factory.policies = dict(data=policy.ref.model_dump(mode="json"))
    source, _ = factory.source("SYNTHETIC actual model input, unrelated to request bytes")
    request_body = b'{"model":"synthetic-model","input":"SYNTHETIC physical request"}'
    alias, alias_blob = factory.source(request_body.decode())

    run_id, invocation = uuid4(), uuid4()
    manifest = RuntimeRef(record_kind="context_assembly", record_id=uuid4())
    repo.append_runtime(project, manifest, dict(contract="synthetic-parent-privacy-manifest/1"))
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO evaluation_writing_runs
            (project_id,run_id,actor_id,input_fingerprint,manifest_id,status)
            VALUES(:p,:r,:actor,:hash,:manifest,'prepared')""",
            p=project,
            r=run_id,
            actor=repo.actor_id,
            hash=digest(dict(test="execution-parent-privacy")),
            manifest=manifest.record_id,
        )
    bound = bind(repo, project, run_id, [dict(purpose="generation", ref=source.ref.model_dump(mode="json"))])
    saved = SavedExchange(repo, project, run_id, bound)
    saved.source = source.ref
    saved.invocation_id = invocation
    saved.physical_id = uuid5(invocation, "source-turn:0")
    saved.alias = alias.ref
    root_body = saved.owned(b'{"model":"synthetic-model","input":"SYNTHETIC root request"}')
    saved.root_request = saved.publish(
        dict(
            contract="model-request-v1",
            invocation_id=str(invocation),
            run_id=str(run_id),
            stage="draft",
            context={},
            request_blob=root_body.reference.model_dump(mode="json"),
        ),
        [root_body],
        record_id=uuid5(invocation, "request"),
    )
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO evaluation_model_invocations
            (project_id,run_id,invocation_id,stage,status,request_record_id)
            VALUES(:p,:r,:i,'draft','tool_running',:request)""",
            p=project,
            r=run_id,
            i=invocation,
            request=saved.root_request.record_id,
        )
    physical = saved.owned(request_body)
    saved.request_blob = physical.reference
    assert alias_blob.sha256 == saved.request_blob.sha256
    assert alias_blob.storage_key != saved.request_blob.storage_key
    saved.request = saved.publish(
        dict(
            contract="model-request-v1",
            invocation_id=str(saved.physical_id),
            run_id=str(run_id),
            stage="draft",
            context=dict(source_tool_turn=dict(root_invocation_id=str(invocation), turn_index=0)),
            request_blob=physical.reference.model_dump(mode="json"),
        ),
        [physical],
        record_id=uuid5(saved.physical_id, "request"),
    )
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO evaluation_model_turns
            (project_id,root_invocation_id,turn_index,invocation_id,status,request_record_id)
            VALUES(:p,:root,0,:physical,'submitting',:request)""",
            p=project,
            root=invocation,
            physical=saved.physical_id,
            request=saved.request.record_id,
        )
    saved.refresh_valid_inputs()
    return saved
