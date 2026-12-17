"""Collect one writing step and its private request and response data."""

from uuid import uuid4, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.private_journal.store import save


class Publication:
    def __init__(self, journal, invocation):
        self.owner, self.invocation = journal, invocation
        self.journal = getattr(journal, "journal", journal)
        self.root = getattr(journal, "root", invocation)
        self.run_id = self.root["run_id"]
        self.views, self.blobs = [], {}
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

    def for_submission(self):
        from copy import copy

        submission = copy(self)
        submission.views = list(self.views)
        submission.event_callbacks = dict(self.event_callbacks)
        submission.usage = {}
        return submission

    def _finish(self):
        self.finished = True

    def blob(self, data, media="application/json"):
        key = data, media
        if key not in self.blobs:
            self.blobs[key] = prepare(data, self.journal.project, media)
        return self.blobs[key].reference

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
        for operation in self.event_callbacks.values():
            operation()
        ledger = getattr(self.owner, "ledger", None)
        if ledger is not None:
            ledger.committed(row)
        self.blobs.clear()
        if failure:
            raise failure
        return row
