"""Physical model turns: attempts, retries, usage accounting and their saved evidence."""

import json
from uuid import UUID, uuid4, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError, RunFailure
from podgen.persistence.private_journal.contracts import SemanticResult, Step
from podgen.persistence.private_journal.current_state import identity_row
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.private_journal.state import turn
from podgen.persistence.private_journal.store import save
from podgen.runtime.editorial.workflow import load_unique_json
from podgen.writing.prompt_cache import VERSIONS

FIELDS = (
    "project_id",
    "root_invocation_id",
    "turn_index",
    "invocation_id",
    "status",
    "request_record_id",
    "provider_response_id",
    "input_tokens",
    "output_tokens",
)


def descriptor(row):
    return {key: row[key] for key in FIELDS}


def invocation(root, row):
    result = dict(root)
    result.pop("response_record_id", None)
    result.update(row)
    result.update(stage=root["stage"], attempt_index=0, output_record_id=None)
    return result


def writing_step(phase):
    result = getattr(phase, "semantic_result", None)
    state = {}
    if phase.state:
        status, fields = phase.state
        state = dict(status=status, **fields)
        if "provider_id" in state:
            state["provider_response_id"] = state.pop("provider_id")
        if "output_ref" in state:
            state["output_record_id"] = str(state.pop("output_ref").record_id)
    step = Step(
        run_id=phase.run_id,
        attempt_id=phase.root["invocation_id"],
        step_id=phase.step_id,
        step_index=phase.turn_index,
        kind=phase.kind,
        operation_id=phase.operation_id or uuid4(),
        usage=phase.usage,
        remaining_before_submit=phase.remaining_before_submit,
        last_input_id=phase.journal.execution.prepare(phase.run_id),
        views=tuple(phase.views),
        objects=tuple(phase.blobs.values()),
        state=state,
        physical=phase.physical,
    )
    if result:
        step.kind = "attempt_output"
        step.semantic_result = result
    return step


class Publication:
    def __init__(self, journal, invocation):
        self.owner, self.invocation = journal, invocation
        self.journal = getattr(journal, "journal", journal)
        self.root = getattr(journal, "root", invocation)
        self.run_id = self.root["run_id"]
        self.views, self.blobs = [], {}
        self.event_callbacks = {}
        self.state, self.physical = None, None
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

    def record(self, payload, *, record_id=None, kind="tool_execution", replay=False):
        identity = record_id or uuid4()
        ref = RuntimeRef(record_kind=kind, record_id=identity)
        self.views.append(
            dict(
                record_id=str(identity),
                record_kind=kind,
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
        if provider or kind == "provider_response":
            self.transition(
                self.state[0] if self.state else self.invocation["status"],
                provider_id=provider,
                response_record_id=str(ref.record_id) if kind == "provider_response" else None,
            )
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
            # The step write checks its recorded inputs in the same transaction.
            getattr(guard, "checkpoint", guard)()

        step = writing_step(self)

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
        for operation in self.event_callbacks.values():
            operation()
        self.blobs.clear()
        if failure:
            raise failure
        return row


def rows(journal, root):
    from podgen.persistence.private_journal.state import turns

    return turns(journal, root)


def events(journal, root, *, kinds=None):
    references = [
        RuntimeRef(record_kind="tool_execution", record_id=event["record_id"])
        for event in journal.events(root)
        if kinds is None or event["event_kind"] in kinds
    ]
    records = []
    with journal.read_operation():
        for offset in range(0, len(references), 64):
            batch = references[offset : offset + 64]
            records.extend(
                dict(record, _record_id=ref.record_id)
                for ref, record in zip(batch, journal.read_many(batch), strict=True)
            )
    return records


class EventHistory:
    """Invocation-local immutable event cache; each relevant receipt is loaded at most once."""

    KINDS = {
        "source_tool_call",
        "source_tool_result",
    }

    def __init__(self, journal, root, request=None, prefix=()):
        from podgen.runtime.models.read_navigation import ReadingLinks

        self.journal = journal
        self.records = events(journal, root, kinds=self.KINDS)
        self.reading = ReadingLinks(request)
        for row in [*prefix, *self.records]:
            if row["event_kind"] == "source_tool_result":
                self.reading.remember(row["data"])

    def of_kind(self, kind):
        return [record for record in self.records if record["event_kind"] == kind]

    def for_call(self, kind, index):
        return [row for row in self.of_kind(kind) if row["data"].get("call_index") == index]

    def appended(self, ref, kind, *, data=None, record=None):
        if kind in self.KINDS:
            self.records.append(
                dict(record if record is not None else self.journal.read(ref), _record_id=ref.record_id)
            )
            if kind == "source_tool_result":
                self.reading.remember(self.records[-1]["data"])


class TurnJournal:
    def __init__(self, journal, root, index, *, saved=None):
        self.journal, self.root, self.index = journal, root, index
        self.saved = saved

    def __getattr__(self, name):
        return getattr(self.journal, name)

    def _row(self, tx=None):

        value = turn(self.journal, self.root, self.index)
        if value is None:
            return None

        return invocation(self.root, value)

    def prepare(self, body):
        turn, phase, _ = self.stage_prepare(body)
        if phase is not None:
            phase.commit()
        return turn

    def stage_prepare(self, body, **options):

        return stage_prepare(self, body, **options)

    def publication(self, invocation):

        return Publication(self, invocation)

    def transition(self, invocation, status, **fields):
        phase = self.publication(invocation)
        phase.transition(status, **fields)
        return phase.commit()

    def event_binding(self, invocation, data):
        value = dict(data or {})
        provider = value.pop("provider_response_id", None)
        if provider:
            value["turn_provider_response_id"] = provider
        value.update(
            source_turn_index=self.index,
            source_turn_id=str(invocation["invocation_id"]),
            turn_request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
        )
        return self.root, value

    def event(self, invocation, kind, *, reply=None, data=None):
        phase = self.publication(invocation)
        ref = phase.event(kind, reply=reply, data=data)
        phase.commit()
        return ref


def request_payload(body):
    version = body.get("metadata", {}).get("podgen_prompt_cache_layout")
    if version not in (None, "", *VERSIONS):
        raise ContractError("unsupported_prompt_cache_layout")
    if version not in VERSIONS:
        return load_unique_json(body["input"][0]["content"][0]["text"])
    # The saved conversation also contains provider reasoning and tool exchanges.
    # Extract the user commission without mutating or folding those items into it.
    users = []
    for item in body["input"]:
        if not isinstance(item, dict):
            raise ContractError("invalid_multipart_input_item")
        role = item.get("role")
        if role == "user":
            users.append(item)
        elif role in ("system", "developer", "assistant"):
            continue
        elif (
            role is None
            and item.get("type") == "web_search_call"
            and any(tool.get("type") == "web_search" for tool in body.get("tools", []))
        ):
            continue
        elif role is None and item.get("type") in (
            "reasoning",
            "function_call",
            "function_call_output",
            "anthropic_assistant",
        ):
            continue
        else:
            raise ContractError("invalid_multipart_input_item")
    if len(users) != 1:
        raise ContractError("invalid_multipart_user_payload")
    result = {}
    for part in users[0]["content"]:
        if part["type"] != "input_text":
            raise ContractError("invalid_multipart_user_payload")
        value = load_unique_json(part["text"])
        if not isinstance(value, dict):
            raise ContractError("invalid_multipart_user_payload")
        for key, item in value.items():
            if key in result:
                raise ContractError("duplicate_multipart_payload_field", key)
            result[key] = item
    if "additional_support" in result:
        extra = result.pop("additional_support")
        support = result.setdefault("support", [])
        if not isinstance(support, list) or not isinstance(extra, list):
            raise ContractError("invalid_multipart_user_payload")
        support.extend(extra)
    return result


def final_response(journal, root, turn, usage):
    """A role points to the exact response of its last model turn."""
    phase = journal.publication(root)
    phase.transition(
        "response_completed",
        provider_id=turn["provider_response_id"],
        response_record_id=turn["response_record_id"],
        input_tokens=usage["input"],
        output_tokens=None if usage["unknown"] else usage["known_output"],
    )
    return phase


def complete(journal, payload, reference, response):
    invocation = dict(
        run_id=UUID(payload["run_id"]), invocation_id=UUID(payload["invocation_id"]), stage=payload["stage"]
    )
    phase = response or journal.publication(invocation)
    if phase.journal is not journal or any(phase.root[key] != value for key, value in invocation.items()):
        raise ContractError("role_response_owner_mismatch")
    phase.semantic_result = SemanticResult(reference, payload)
    phase.transition("completed", output_ref=reference)
    return phase.commit()


def stage_candidate(phase, body, index, original):
    phase.turn_index = index
    root = phase.root
    identity = uuid5(root["invocation_id"], f"source-turn:{index}")
    blob = phase.blob(json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid5(identity, f"request/3/{blob.sha256}"))
    turn = dict(
        root,
        project_id=phase.journal.project,
        invocation_id=identity,
        root_invocation_id=root["invocation_id"],
        turn_index=index,
        status="prepared",
        request_record_id=ref.record_id,
        input_tokens=None,
        output_tokens=None,
        provider_response_id=None,
        output_record_id=None,
        attempt_index=0,
    )
    turn.pop("response_record_id", None)
    context = dict(
        original["context"],
        source_tool_turn=dict(root_invocation_id=str(root["invocation_id"]), turn_index=index),
    )
    record = dict(
        contract="model-request-v1",
        invocation_id=str(identity),
        run_id=str(root["run_id"]),
        stage=root["stage"],
        request_blob=blob.model_dump(mode="json"),
        request_hash=blob.sha256,
        context=context,
    )
    overrides = dict(source_tool_turn=context["source_tool_turn"])
    canonical = {key: value for key, value in record.items() if key != "context"}
    canonical.update(
        context_parent_ref=RuntimeRef(
            record_kind="tool_execution", record_id=root["request_record_id"]
        ).model_dump(mode="json"),
        context_overrides=overrides,
    )
    phase.record(canonical, record_id=ref.record_id, replay=True)
    phase.physical = descriptor(turn)
    return turn, (body, record)


def stage_prepare(owner, body, *, original_record=None, retained=None):
    if owner.saved is None:
        previous = owner._row()
    else:
        saved = owner.saved.get(owner.index)
        previous = invocation(owner.root, saved) if saved else None
    if previous is not None:
        return previous, None, retained or owner.journal.request_snapshot(previous)
    phase = owner.publication(owner.root)
    original = (
        original_record
        if original_record is not None
        else owner.journal.read(
            RuntimeRef(record_kind="tool_execution", record_id=owner.root["request_record_id"])
        )
    )
    turn, snapshot = stage_candidate(phase, body, owner.index, original)
    phase.invocation = turn
    return turn, phase, snapshot
