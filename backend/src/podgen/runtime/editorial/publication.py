"""Collect one writing step and its private request and response data."""

from uuid import uuid4, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.private_journal.contracts import operation_id
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.private_journal.store import save


class Publication:
    def __init__(self, journal, invocation):
        self.owner, self.invocation = journal, invocation
        self.journal = getattr(journal, "journal", journal)
        self.root = getattr(journal, "root", invocation)
        self.run_id = self.root["run_id"]
        self.views, self.blobs, self.committed = [], {}, []
        self.private_uses = []
        self.event_callbacks = {}
        self.state, self.physical, self.request_snapshot = None, None, None
        self.finished = False
        self.turn_index = invocation.get("turn_index")
        self.kind = "observation"
        self.operation_id = None
        self.remaining_before_submit = None
        self.usage = {}

    @property
    def step_id(self):
        attempt = self.root["invocation_id"]
        return attempt if self.turn_index is None else uuid5(attempt, f"source-turn:{self.turn_index}")

    def count_started(self, identity, *, operation=None):
        self.kind = "count_intent"
        self.operation_id = operation or operation_id(self.step_id, "count", identity)
        self.usage[self.operation_id] = dict(count_calls=1, uncertain_calls=1)

    def counted(self, identity, *, operation=None):
        self.kind = "count_receipt"
        self.operation_id = operation or operation_id(self.step_id, "count", identity)
        self.usage[self.operation_id] = dict(count_calls=1)

    def reuse_count(self, receipt, count):
        self.usage[operation_id(self.step_id, "count_reuse", receipt.identity)] = dict(count_reuses=1)
        self.event(
            "count_receipt_reused",
            data=dict(
                count_ref=receipt.reference.model_dump(mode="json"),
                count_identity=receipt.identity,
                input_tokens=count,
            ),
        )

    def absorb(self, phase, *, prepend=False, defer=False):
        if phase.finished or phase.run_id != self.run_id:
            raise RuntimeError("invalid_publication_merge")
        self.views = phase.views + self.views if prepend else self.views + phase.views
        self.usage.update(phase.usage)
        self.blobs.update(phase.blobs)
        self.private_uses.extend(phase.private_uses)
        self.committed.extend(phase.committed)
        self.event_callbacks.update(phase.event_callbacks)
        if phase.physical is not None:
            self.physical = phase.physical
            self.request_snapshot = phase.request_snapshot
        if defer:
            # A received count stays independently publishable until a new
            # combined intent has passed its final dispatch check.
            self.committed.append(phase._finish)
        else:
            phase._finish()

    def _finish(self):
        self.finished = True

    def blob(self, data, media="application/json"):
        key = data, media
        if key not in self.blobs:
            self.blobs[key] = prepare(data, self.journal.project, media)
        return self.blobs[key].reference

    def reuse_blob(self, reference, owner_reference):
        self.private_uses.append((reference, owner_reference))
        return reference

    def record(
        self, payload, *, record_id=None, kind="tool_execution", replay=False, projection="identity/3"
    ):
        identity = record_id or uuid4()
        ref = RuntimeRef(record_kind=kind, record_id=identity)
        self.views.append(
            dict(
                record_id=str(identity),
                record_kind=kind,
                projection=projection,
                payload=dict(payload, journal_version="execution-journal/3"),
            )
        )
        return ref

    def event(self, kind, *, reply=None, data=None, history=None):
        root, value = self.owner.event_binding(self.invocation, data)
        payload = dict(
            contract="model-invocation-event-v1",
            invocation_id=str(root["invocation_id"]),
            event_kind=kind,
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=root["request_record_id"]
            ).model_dump(mode="json"),
            data=value,
        )
        if reply is not None:
            for field, raw in (
                ("response_blob", reply.body),
                ("wire_response_blob", getattr(reply, "wire_response", None)),
                ("wire_request_blob", getattr(reply, "request_body", None)),
            ):
                if raw is not None:
                    payload[field] = self.blob(raw).model_dump(mode="json")
            payload.update(
                provider_http_status=reply.status_code,
                provider_request_id=reply.request_id,
                secret_redacted=reply.redacted,
            )
        ref = self.record(payload)
        saved = self.views[-1]["payload"]
        provider = (data or {}).get("provider_response_id")
        if provider:
            self.transition(self.state[0] if self.state else self.invocation["status"], provider_id=provider)
        history = history if history is not None else getattr(self.owner, "history", None)
        if history is not None:
            self.event_callbacks[ref.record_id] = lambda: history.appended(
                ref, kind, data=value, record=saved
            )
        return ref

    def transition(self, status, **fields):
        self.state = (
            status,
            dict(self.state[1] if self.state else {}, **{k: v for k, v in fields.items() if v is not None}),
        )

    def capture_count_after_dispatch_failure(self, input_tokens):
        # A resumed count already exists. A losing delivery must never rewind the winner.
        if self.finished or self.invocation["status"] == "counted":
            return
        removed = {
            view["record_id"] for view in self.views if view["payload"].get("event_kind") == "submit_intent"
        }
        self.views = [view for view in self.views if view["record_id"] not in removed]
        self.event_callbacks = {
            key: callback for key, callback in self.event_callbacks.items() if str(key) not in removed
        }
        if self.views:
            self.usage.pop(operation_id(self.step_id, "submit"), None)
            self.operation_id = None
            self.remaining_before_submit = None
            self.kind = "count_receipt"
            self.state = "counted", dict(input_tokens=input_tokens)
            return self.commit()

    def commit(self, *, guard=None):
        if self.finished:
            raise RuntimeError("publication_already_committed")
        if guard is not None:
            prepare_guard = getattr(guard, "prepare_publication", None)
            (prepare_guard if prepare_guard is not None else guard)()
        from podgen.persistence.private_journal.current_state import identity_row

        from .step import writing_step

        step = writing_step(self, action=guard is not None)
        from podgen.domain.errors import RunFailure

        failure = None
        try:
            output = save(self.journal, step)
        except RunFailure as error:
            if error.code != "run_token_usage_overflow":
                raise
            # Keep the raw response and prior reservation even when usage cannot be represented.
            failure = error
            step.usage.clear()
            step.state = dict(status="validation_failed")
            output = save(self.journal, step)
        self._finish()
        self.entry_id = step.entry_id
        row = (
            identity_row(output) if output is not None else dict(self.invocation, **identity_row(step.state))
        )
        if self.physical is not None:
            physical = dict(self.physical)
            physical.update(step.state)
            self.journal.execution.remember_physical(
                self.run_id, self.root["invocation_id"], physical, self.request_snapshot
            )
        elif self.invocation.get("turn_index") is not None:
            cached = self.journal.execution.current_physical(
                self.run_id, self.root["invocation_id"], self.invocation["turn_index"]
            )
            if cached:
                self.journal.execution.remember_physical(
                    self.run_id, self.root["invocation_id"], row, cached[1]
                )
        for operation in (*self.committed, *self.event_callbacks.values()):
            operation()
        ledger = getattr(self.owner, "ledger", None)
        if ledger is not None:
            ledger.committed(row)
        self.blobs.clear()
        if failure:
            raise failure
        return row
