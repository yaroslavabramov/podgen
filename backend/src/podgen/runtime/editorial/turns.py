"""Physical model turns: attempts, retries, usage accounting and their saved evidence."""

import json
from copy import deepcopy
from uuid import UUID, uuid4, uuid5

import tiktoken

from podgen.domain import cost_budget
from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError, RunFailure
from podgen.domain.technical_recovery_policy import MAX_STAGE_REPLACEMENTS, STATES
from podgen.persistence.private_journal.contracts import SemanticResult, Step, operation_id
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.private_journal.store import save
from podgen.runtime.editorial.workflow import base_stage, is_reading, load_unique_json
from podgen.runtime.models.messages_tool_policy import KEY, NAVIGATION
from podgen.runtime.models.messages_wire import messages_request
from podgen.runtime.models.response_content import binding_error, output_text
from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
from podgen.runtime.requests.source_tool_contract import applies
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


SCHEMA_MESSAGES = frozenset(
    {
        "The compiled grammar is too large, which would cause performance issues. Simplify your tool schemas or reduce the number of strict tools.",
        "Schema is too complex for compilation.",
    }
)


def credit(response):
    try:
        return (
            isinstance(response, dict)
            and response.get("id") is None
            and response.get("response_id") is None
            and response["error"]["code"] == "credit_balance_exhausted"
            and response["error"].get("response_id") is None
        )
    except (KeyError, TypeError, AttributeError):
        return False


def schema(response, request, native):
    try:
        return (
            response.get("type") == "error"
            and response.get("id") is None
            and response.get("response_id") is None
            and response.get("usage") is None
            and response["error"].get("type") == "invalid_request_error"
            and response["error"].get("message") in SCHEMA_MESSAGES
            and not any(response["error"].get(key) is not None for key in ("id", "response_id", "usage"))
            and request["model"].startswith("claude-")
            and KEY not in request.get("metadata", {})
            and any(
                tool.get("strict") is True and tool.get("name") in NAVIGATION
                for tool in native.get("tools", [])
            )
            and native == messages_request(request)
        )
    except (KeyError, TypeError, AttributeError, ValueError):
        return False


def incoming(journal, invocation, fault, operation):
    if operation != "submit" or fault.ambiguous or fault.reply is None:
        return None
    from podgen.runtime.editorial.workflow import load_unique_json

    try:
        response = load_unique_json(fault.reply.body)
        if fault.code == "provider_http_429" and fault.reply.status_code == 429 and credit(response):
            return "credit_refusal"
        if (
            fault.code == "provider_http_400"
            and fault.reply.status_code == 400
            and fault.reply.request_body is not None
        ):
            request = journal.request(invocation)
            native = load_unique_json(fault.reply.request_body)
            if schema(response, request, native):
                return "schema_refusal"
    except (ValueError, TypeError):
        return None
    return None


def refused_without_generation(row):
    return row["status"] == "failed" and row.get("failure_code") in ("credit_refusal", "schema_refusal")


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
        from podgen.persistence.private_journal.current_state import identity_row

        step = writing_step(self)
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

    def __init__(self, journal, root):
        self.journal = journal
        self.records = events(journal, root, kinds=self.KINDS)

    def of_kind(self, kind):
        return [record for record in self.records if record["event_kind"] == kind]

    def for_call(self, kind, index):
        return [row for row in self.of_kind(kind) if row["data"].get("call_index") == index]

    def appended(self, ref, kind, *, data=None, record=None):
        if kind in self.KINDS:
            self.records.append(
                dict(record if record is not None else self.journal.read(ref), _record_id=ref.record_id)
            )


class TurnJournal:
    def __init__(self, journal, root, index, *, saved=None):
        self.journal, self.root, self.index = journal, root, index
        self.saved = saved

    def __getattr__(self, name):
        return getattr(self.journal, name)

    def _row(self, tx=None):
        from podgen.persistence.private_journal.state import turn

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


def charged(row):

    return row.get("submitted", False) and not refused_without_generation(row)


def usage(journal, root, output_limit):
    return summarize(rows(journal, root), output_limit)


def summarize(turns, output_limit):
    usage = dict(input=0, output=0, known_output=0, unknown=False)
    for row in turns:
        accumulate(usage, row, output_limit)
    return usage


def accumulate(usage, row, output_limit):
    if charged(row):
        output = row.get("output_tokens")
        usage["input"] += row.get("input_tokens") or 0
        usage["output"] += output if output is not None else output_limit
        usage["known_output"] += output or 0
        usage["unknown"] |= output is None


def submit(phase, invocation, output_limit, reserved, estimate):
    phase.kind = "submit_intent"
    phase.operation_id = operation_id(phase.step_id, "submit")
    amounts = dict(
        generation_calls=1,
        input_reserved=estimate,
        output_reserved=output_limit,
        uncertain_calls=1,
    )
    if reserved is not None:
        amounts["cost_microusd"] = reserved
    phase.usage[phase.operation_id] = amounts
    phase.event(
        "submit_intent",
        data=dict(client_request_id=str(invocation["invocation_id"]), output_reserved=output_limit),
    )
    phase.transition("submitting", input_tokens=estimate, submitted=True)


def response(phase):
    phase.kind = "provider_receipt"
    phase.operation_id = operation_id(phase.step_id, "submit")


def rejected(phase):
    phase.usage[operation_id(phase.step_id, "submit")] = dict(generation_calls=1, rejected_calls=1)


def settle(phase, body, value, manifest):
    usage = value["usage"]
    details = usage.get("input_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    amounts = dict(
        generation_calls=1,
        input_tokens=usage.get("input_tokens") or 0,
        output_tokens=usage["output_tokens"],
        cached_input_tokens=cached
        if type(cached) is int and 0 <= cached <= (usage.get("input_tokens") or 0)
        else 0,
    )
    budget = cost_budget.active(manifest)
    if budget is not None:
        try:
            amounts["cost_microusd"] = cost_budget.charge(budget, body["model"], value)
        except ContractError:
            # Incomplete pricing data cannot release the original reservation.
            return
    phase.usage[phase.operation_id] = amounts


# Headroom for the already allowed reading/tool turns. Cached and repeated input
# still counts against the technical run ceiling; this does not increase stage/turn limits.
PRODUCTION_RUN_LIMITS = dict(
    max_total_input_tokens=4194304, max_total_output_tokens=393216, max_elapsed_seconds=14400
)


def estimate_input(body):
    """Size text, schemas and tool calls locally. Only the response reports usage."""
    payload = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return len(tiktoken.get_encoding("o200k_base").encode_ordinary(payload))


def visible_sizes(body):
    values = dict(instructions=body["instructions"], input=body["input"])
    if "format" in body["text"]:
        values["schema"] = body["text"]["format"]["schema"]
    if body.get("tools"):
        values["tools"] = body["tools"]
    sizes = {
        name: len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())
        for name, value in values.items()
    }
    return dict(**sizes, total=sum(sizes.values()))


REVIEW_REPAIRS = frozenset({"anchor_repair", "link_repair"})


def attempt_identity(run_id, stage, index, kind, parent):
    if index == 0:
        return uuid5(run_id, "invocation:" + stage)
    if kind in REVIEW_REPAIRS:
        return uuid5(run_id, "invocation:" + stage + ":" + kind.replace("_", "-") + ":1")
    if kind == "total_input_retry":
        return uuid5(parent["invocation_id"], "total-input-budget-retry:1")
    if kind == "technical_retry":
        return uuid5(parent["invocation_id"], "technical-recovery:1")
    if kind == "recheck_evidence_retry":
        return uuid5(parent["invocation_id"], "recheck-evidence-retry:1")
    raise Conflict("unknown_attempt_kind")


def validate_preparation(rows, stage, index, kind, operation, parent_id):
    parent = next((row for row in rows if row["invocation_id"] == parent_id), None)
    if index == 0:
        valid = not rows and kind == "role" and operation == "role" and parent_id is None
    elif parent and rows[-1]["invocation_id"] == parent_id and index == rows[-1]["attempt_index"] + 1:
        if kind in REVIEW_REPAIRS:
            valid = (
                is_reading(stage)
                and operation == kind
                and (kind == "anchor_repair" or base_stage(stage) == "reader-review")
                and parent["operation_kind"] == "role"
                and parent["status"] == "validation_failed"
                and not any(row["attempt_kind"] in REVIEW_REPAIRS for row in rows)
            )
        elif kind == "total_input_retry":
            valid = (
                operation == parent["operation_kind"] == "role" and parent["status"] == "validation_failed"
            )
        elif kind == "technical_retry":
            valid = (
                operation == parent["operation_kind"]
                and parent["status"] in STATES
                and sum(row["attempt_kind"] == "technical_retry" for row in rows) < MAX_STAGE_REPLACEMENTS
            )
        elif kind == "recheck_evidence_retry":
            valid = (
                stage.startswith("fact-review-")
                and operation == parent["operation_kind"] == "role"
                and parent["status"] in ("tool_running", "prepared")
                and not any(row["attempt_kind"] == "recheck_evidence_retry" for row in rows)
            )
        else:
            valid = False
    else:
        valid = False
    if not valid:
        raise Conflict("invalid_attempt_parent")
    return parent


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


class StageCompletion:
    """One invocation, scoped to its caller's validation of the returned text."""

    def __init__(self, journal, invocation):
        self.journal, self.invocation = journal, invocation
        self.response = None

    def accept(self, record):
        return self.journal.complete(record, response=self.response)

    def reject(self, **details):
        phase = self.response or self.journal.publication(self.invocation)
        phase.event("output_validation_error", data=details)
        code = details.get("code")
        phase.transition(
            "validation_failed", failure_code=code if code and code.isidentifier() else "invalid_output"
        )
        return phase.commit()

    def persist(self):
        # A material request reads the saved usage before preparing its outcome.
        if self.response is not None:
            self.response.commit()
            self.response = None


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


class MaterialPending(RunFailure):
    """Keep the standalone writing API's suspension code and the exact resume target."""

    def __init__(self, root, result):
        super().__init__(
            "source_material_handoff_pending",
            run_id=root["run_id"],
            invocation_id=root["invocation_id"],
        )
        self.stage = root["stage"]
        self._result = result

    def research_child(self) -> UUID:
        # A standalone tool may wait for a manual source. Only a bound
        # commission permits the episode coordinator to schedule paid work.
        if self._result.get("contract") not in ("targeted-research-handoff/1", "targeted-research-handoff/2"):
            raise ContractError("episode_research_handoff_missing")
        return UUID(self._result["child_run_id"])


def saved_text(journal, original, *, code):
    """The exact output text of a completed, rejected role or anchor-selection response."""
    if (
        original["status"] != "validation_failed"
        or original["operation_kind"] not in ("role", "anchor_repair")
        or not original["provider_response_id"]
    ):
        raise RunFailure(code)
    request = journal.request(original)
    identity = original.get("response_record_id")
    if not identity:
        raise RunFailure(code)
    ref = RuntimeRef(record_kind="tool_execution", record_id=identity)
    record = journal.read(ref)
    # The response belongs to the physical tool request. A retry still uses
    # the role's initial request, including its original tool declarations.
    actual = request
    if turn := record.get("data", {}).get("turn_request_ref"):
        actual = journal.request(dict(request_record_id=RuntimeRef.model_validate(turn).record_id))
    try:
        response = load_unique_json(journal.read_blob(ref, BlobRef.model_validate(record["response_blob"])))
        if response["status"] != "completed" or binding_error(
            response, actual, original["provider_response_id"]
        ):
            raise ValueError()
        text = output_text(
            response, web_search=any(t.get("type") == "web_search" for t in request.get("tools", []))
        )
        load_unique_json(text)
        return text, request, ref
    except (ValueError, TypeError, KeyError):
        raise RunFailure(code) from None


def rejected_output(journal, original, model, *, code):
    if original["operation_kind"] != "role":
        raise RunFailure(code)
    text, request, ref = saved_text(journal, original, code=code)
    try:
        return model.model_validate_json(text), request, ref
    except ValueError:
        raise RunFailure(code) from None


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
        snapshot = retained or owner.journal.request_snapshot(previous)
        if snapshot[0] != body:
            raise Conflict("source_tool_turn_request_changed")
        return previous, None, snapshot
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


def unsent_without_generation(row):
    return (
        row["status"] == "validation_failed"
        and not row.get("submitted")
        and row.get("failure_code") in ("run_token_budget_exceeded", "run_cost_budget_exceeded")
    )


def attempt_usage(journal, row, output_reservation, *, manifest=None):
    from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
    from podgen.runtime.requests.source_tool_contract import applies

    if row["status"] == "completed" and row["input_tokens"] is not None and row["output_tokens"] is not None:
        return dict(input=row["input_tokens"], output=row["output_tokens"])
    if row["operation_kind"] == "role" and applies(
        row["stage"], (manifest if manifest is not None else journal.manifest(row["run_id"])).get(TOOL_KEY)
    ):
        value = usage(journal, row, output_reservation)
        return dict(input=value["input"], output=value["output"])
    if unsent_without_generation(row) or refused_without_generation(row):
        return dict(input=0, output=0)
    return dict(
        input=row["input_tokens"] or 0,
        output=row["output_tokens"] if row["output_tokens"] is not None else output_reservation,
    )


def prior_attempt_usage(journal, invocation, profile, *, manifest=None):
    if invocation["attempt_index"] == 0:
        return dict(input=0, output=0)
    if manifest is None:
        manifest = journal.manifest(invocation["run_id"])
    prior = [
        attempt_usage(journal, row, profile.output_limit, manifest=manifest)
        for row in journal.attempts(invocation["run_id"], invocation["stage"])
        if row["attempt_index"] < invocation["attempt_index"]
    ]
    return {key: sum(row[key] for row in prior) for key in ("input", "output")}


def original_invocation(journal, invocation):
    current = invocation
    seen = set()
    while current["operation_kind"] != "role":
        if current["invocation_id"] in seen or current.get("parent_invocation_id") is None:
            raise Conflict("source_tool_origin_missing")
        seen.add(current["invocation_id"])
        current = next(
            (
                row
                for row in journal.attempts(current["run_id"], current["stage"])
                if row["invocation_id"] == current["parent_invocation_id"]
            ),
            None,
        )
        if current is None:
            raise Conflict("source_tool_origin_missing")
    return current


def successful_read_passages(journal, invocation):
    root = original_invocation(journal, invocation)

    return [
        record["data"]["result"]["passage"]
        for ancestor in lineage(journal, root)
        for record in events(journal, ancestor, kinds={"source_tool_result"})
        if record["event_kind"] == "source_tool_result"
        and record["data"]["name"] == "read_source"
        and "passage" in record["data"]["result"]
        and "error" not in record["data"]["result"]
    ]


def commission_invocation(journal, invocation):
    """The first role attempt owns the semantic assignment across operational retries."""
    root = original_invocation(journal, invocation)

    return lineage(journal, root)[0]


def failed_request(journal, root):
    if root["operation_kind"] != "role" or not applies(
        root["stage"], journal.manifest(root["run_id"]).get(TOOL_KEY)
    ):
        return root

    turns = rows(journal, root)
    if not turns or turns[-1]["status"] != root["status"]:
        raise RunFailure(
            "source_tool_retry_not_eligible", run_id=root["run_id"], invocation_id=root["invocation_id"]
        )
    return turns[-1]


def prepare_retry(journal, parent, request, attempt_kind, *, metadata=None, **details):
    run, stage = parent["run_id"], parent["stage"]
    index = parent["attempt_index"] + 1
    identity = attempt_identity(run, stage, index, attempt_kind, parent)
    body = deepcopy(journal.request(request))
    body["metadata"].update(
        podgen_invocation_id=str(identity),
        podgen_attempt_index=str(index),
        podgen_parent_invocation_id=str(parent["invocation_id"]),
        **(metadata or {}),
    )
    if "turn_index" in request:
        details["source_tool_resume"] = dict(
            source_root_invocation_id=str(parent["invocation_id"]),
            turn_invocation_id=str(request["invocation_id"]),
            turn_index=request["turn_index"],
        )
    return journal.prepare(
        run,
        stage,
        body,
        journal.request_record(parent)["context"],
        attempt_index=index,
        parent_invocation_id=parent["invocation_id"],
        attempt_kind=attempt_kind,
        operation_kind=parent["operation_kind"],
        authorization=details,
    )


def lineage(journal, root):
    """Operational parents supply receipts only; independent editorial repairs use their own origin."""
    result, seen = [root], {root["invocation_id"]}
    retries = {"total_input_retry", "technical_retry"}
    if root["attempt_kind"] not in retries:
        return result
    rows = {row["invocation_id"]: row for row in journal.attempts(root["run_id"], root["stage"])}
    while root["attempt_kind"] in retries:
        root = rows.get(root["parent_invocation_id"])
        if root is None or root["invocation_id"] in seen:
            raise Conflict("source_tool_resume_origin_missing")
        seen.add(root["invocation_id"])
        result.append(root)
    return list(reversed(result))


def continuation(journal, root):
    return resume_lineage(journal, lineage(journal, root))


def resume_lineage(journal, ancestors, *, receipt_metadata=None):
    """Carry only the previous model turn and the source results needed by the new request."""
    if len(ancestors) == 1:
        return 0, []
    parent, current = ancestors[-2:]
    auth = journal.request_record(current)["authorization"]
    resume = auth.get("source_tool_resume") or {}
    if resume.get("source_root_invocation_id") != str(parent["invocation_id"]):
        raise Conflict("source_tool_resume_authorization_mismatch")
    if receipt_metadata is None:
        records = [
            record
            for ancestor in ancestors[:-1]
            for record in events(journal, ancestor, kinds={"source_tool_result"})
        ]
    else:
        owners = {str(ancestor["invocation_id"]) for ancestor in ancestors[:-1]}
        records = [
            {"data": entry.data}
            for entry in receipt_metadata
            if entry.invocation_id in owners and entry.kind == "source_tool_result"
        ]
    records.sort(key=lambda record: record["data"]["call_index"])
    if [record["data"]["call_index"] for record in records] != list(range(len(records))):
        raise Conflict("source_tool_resume_receipts_changed")
    return resume["turn_index"], records
