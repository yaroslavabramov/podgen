"""Submit one model request per step and run its tool turns. Lost acknowledgements are never silently retried."""

import json
import time
from copy import deepcopy
from uuid import uuid5

import podgen.runtime.editorial.accounting as accounting
import podgen.runtime.editorial.turns as model_turns
from podgen.domain import cost_budget
from podgen.domain.dispatch import before_external, publishing
from podgen.domain.errors import AccessDenied, ContractError, RunFailure
from podgen.domain.source_tools import RESEARCH_TOOLS
from podgen.runtime.editorial.accounting import incoming
from podgen.runtime.editorial.attempts import continuation
from podgen.runtime.editorial.invocation import edits, sections
from podgen.runtime.editorial.invocation.research import append_response, invoke, parse_tool_calls
from podgen.runtime.editorial.invocation.tools import execute_tool
from podgen.runtime.editorial.invocation.turns import ModelTurns
from podgen.runtime.models import provider_contracts, reader_transport
from podgen.runtime.models.contracts import ProviderFault
from podgen.runtime.models.reader_transport import temporary_background
from podgen.runtime.models.response_content import decode_response, output_text
from podgen.runtime.models.web_search import context_limit
from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
from podgen.runtime.requests.source_tool_contract import applies, quick_search


class ModelGateway:
    def __init__(
        self,
        journal,
        provider_factory,
        *,
        sleep=time.sleep,
        poll_seconds=2,
        source_corpus=None,
        total_input_ceiling=None,
        cost_limit_microusd=None,
    ):
        self.journal, self.provider_factory = journal, provider_factory
        self.sleep, self.poll_seconds = sleep, poll_seconds
        self.source_corpus = source_corpus
        self.total_input_ceiling = total_input_ceiling
        # An authorized run-cost grant; None uses the manifest's pinned limit.
        self.cost_limit_microusd = cost_limit_microusd

    def for_turn(self, root, index, *, saved=None):
        from copy import copy

        from podgen.runtime.editorial.turns import TurnJournal

        gateway = copy(self)
        gateway.journal = TurnJournal(self.journal, root, index, saved=saved)
        return gateway

    def _fail(self, invocation, code, *, status="failed", phase=None):
        phase = phase or self.journal.publication(invocation)
        phase.event("failure", data=dict(code=code, status=status))
        phase.transition(status, failure_code=code)
        phase.commit()
        raise RunFailure(code, run_id=invocation["run_id"], invocation_id=invocation["invocation_id"])

    def _fault(self, invocation, fault, operation, *, phase=None):
        phase = phase or self.journal.publication(invocation)
        phase.event(
            "provider_error",
            reply=fault.reply,
            data=dict(code=fault.code, ambiguous=fault.ambiguous, operation=operation),
        )

        reason = incoming(self.journal, invocation, fault, operation)
        if reason:
            accounting.rejected(phase)
        elif operation == "submit" and (
            fault.ambiguous
            or fault.code in ("provider_transport_error", "provider_http_408")
            or fault.code.startswith("provider_http_5")
        ):
            reason = "submission_acknowledgement_unknown"
        phase.transition(
            "outcome_unknown" if fault.ambiguous else "failed", failure_code=reason or fault.code
        )
        phase.commit()
        raise RunFailure(
            fault.code, run_id=invocation["run_id"], invocation_id=invocation["invocation_id"]
        ) from None

    def invoke(self, invocation, profile, *, limits, totals, guard, manifest_snapshot=None):
        text, pending = self.call(
            invocation,
            profile,
            limits=limits,
            totals=totals,
            guard=guard,
            manifest_snapshot=manifest_snapshot,
        )
        if pending is not None:
            pending.commit()
        return text

    def call(self, invocation, profile, *, limits, totals, guard, manifest_snapshot=None):
        """Return the model's text and, after tool turns, the final turn's write still to commit.

        The caller commits that write together with its acceptance or rejection of the text.
        """
        if invocation["status"] == "completed":
            return json.dumps(self.journal.output(invocation)["output"], ensure_ascii=False), None

        manifest_snapshot = (
            manifest_snapshot
            if manifest_snapshot is not None
            else self.journal.manifest(invocation["run_id"])
        )
        contract = manifest_snapshot.get(TOOL_KEY)
        if (
            contract is not None
            and invocation["operation_kind"] == "role"
            and applies(invocation["stage"], contract)
        ):
            try:
                text, response = invoke_tools(
                    self,
                    invocation,
                    profile,
                    contract,
                    limits=limits,
                    totals=totals,
                    guard=guard,
                    manifest_snapshot=manifest_snapshot,
                )
                return text, response
            except ContractError as error:
                self._fail(invocation, error.code, status="validation_failed")
        text = self.invoke_once(
            invocation,
            profile,
            limits=limits,
            totals=totals,
            guard=guard,
            request_snapshot=self.journal.execution.take_first_start(invocation),
            manifest_snapshot=manifest_snapshot,
        )
        return text, None

    def invoke_once(
        self,
        invocation,
        profile,
        *,
        limits,
        totals,
        guard,
        full_response=False,
        prepared_phase=None,
        request_snapshot=None,
        manifest_snapshot=None,
        estimated_input=None,
    ):

        status = invocation["status"]
        if status == "completed":
            return json.dumps(self.journal.output(invocation)["output"], ensure_ascii=False)
        if status in ("failed", "validation_failed", "outcome_unknown"):
            raise RunFailure(
                "invocation_requires_new_attempt_or_reconciliation",
                run_id=invocation["run_id"],
                invocation_id=invocation["invocation_id"],
            )
        with self.journal.read_operation():
            request = (
                request_snapshot
                if request_snapshot is not None
                else self.journal.request_snapshot(invocation)
            )
            manifest = (
                manifest_snapshot
                if manifest_snapshot is not None
                else self.journal.manifest(invocation["run_id"])
            )
        if status == "prepared":
            invocation, provider, reply = submit(
                self,
                prepared_phase or self.journal.publication(invocation),
                profile,
                request,
                manifest,
                limits=limits,
                totals=totals,
                guard=guard,
                estimated_input=estimated_input,
            )
            receipt = self._archive_reply(invocation, reply, request[0], manifest_snapshot=manifest)
        else:
            provider = None
            raw = self.journal.last_response(invocation)
            if raw is None:
                self._fail(invocation, "submission_acknowledgement_unknown", status="outcome_unknown")
            receipt = (invocation, *decode_response(raw, request[0], invocation.get("provider_response_id")))
        response, completed = self._receive(
            receipt, profile, request[0], provider, guard, manifest_snapshot=manifest
        )
        return (response, completed) if full_response else self._output_text(completed, response)

    def _receive(
        self,
        receipt,
        profile,
        body,
        provider,
        guard,
        *,
        reconciled=False,
        manifest_snapshot=None,
    ):
        """Validate a submitted response identically on initial receipt and reconciliation."""
        j = self.journal
        background = temporary_background(body)
        deadline = time.monotonic() + float(profile.timeout_policy.get("poll_deadline_seconds", 1800))
        while True:
            invocation, response, error = receipt
            if error:
                status = "failed"
                if error == "provider_response_id_missing":
                    status = "outcome_unknown"
                elif error == "provider_malformed_response" or (
                    background and error != "provider_invalid_usage"
                ):
                    status = (
                        "waiting"
                        if background and invocation.get("provider_response_id")
                        else "outcome_unknown"
                    )
                self._fail(invocation, error, status=status)
            status, response_id = response.get("status"), response["id"]
            if status == "completed":
                return response, invocation
            if not isinstance(status, str):
                self._fail(invocation, "provider_malformed_status")
            if status not in ("queued", "in_progress"):
                code = {
                    "incomplete": "provider_incomplete",
                    "failed": "provider_failed",
                    "cancelled": "provider_cancelled",
                }.get(status, "provider_unknown_status")
                self._fail(invocation, code)
            if not (background or reconciled or profile.generation_parameters.get("store")):
                self._fail(invocation, "response_not_retrievable", status="outcome_unknown")
            if time.monotonic() >= deadline:
                j.transition(invocation, "waiting", provider_id=response_id)
                raise RunFailure(
                    "provider_poll_deadline",
                    run_id=invocation["run_id"],
                    invocation_id=invocation["invocation_id"],
                )
            self.sleep(self.poll_seconds)
            before_external("model_retrieve", str(invocation["invocation_id"]))
            guard()
            try:
                if provider is None:
                    provider = self.provider_factory(profile)
                reply = provider.retrieve(response_id)
            except ProviderFault as fault:
                # A failed read must not turn a known submitted generation into an unsent failure.
                j.event(invocation, "retrieve_error", reply=fault.reply, data=dict(code=fault.code))
                j.transition(invocation, "waiting", provider_id=response_id)
                raise RunFailure(
                    fault.code, run_id=invocation["run_id"], invocation_id=invocation["invocation_id"]
                ) from None
            receipt = self._archive_reply(invocation, reply, body, manifest_snapshot=manifest_snapshot)

    def _archive_reply(self, invocation, reply, body, *, manifest_snapshot=None, reconciled=False):
        value, error = decode_response(reply.body, body, invocation.get("provider_response_id"))
        if reconciled and error and error not in ("provider_invalid_usage", "provider_response_id_missing"):
            self.journal.event(invocation, "reconciliation_rejected", reply=reply, data=dict(code=error))
            raise RunFailure(error, run_id=invocation["run_id"], invocation_id=invocation["invocation_id"])
        phase = self.journal.publication(invocation)
        accounting.response(phase)
        provider_id = value.get("id") if error in (None, "provider_invalid_usage") else None
        phase.event("provider_response", reply=reply, data={"provider_response_id": provider_id})
        if not error:
            if temporary_background(body) and value.get("status") in ("queued", "in_progress"):
                phase.transition("waiting", provider_id=provider_id)
            if value.get("status") == "completed":
                usage = value.get("usage") or {}
                if usage.get("output_tokens") is not None:
                    manifest = (
                        manifest_snapshot
                        if manifest_snapshot is not None
                        else self.journal.manifest(invocation["run_id"])
                    )
                    accounting.settle(phase, body, value, manifest)
                phase.transition(
                    "response_completed",
                    provider_id=provider_id,
                    input_tokens=usage.get("input_tokens"),
                    output_tokens=usage.get("output_tokens"),
                )
        return phase.commit(), value, error

    def _output_text(self, invocation, response, *, web_search=False):
        try:
            return output_text(response, web_search=web_search)
        except ContractError as error:
            self._fail(invocation, error.code)


def _prepare(phase, profile, manifest, request, estimated_input):
    row = phase.invocation
    body, record = request
    stage = body["metadata"].get("podgen_stage", row.get("stage"))
    provider_contracts.validate(manifest, stage, profile)
    reader_transport.validate(body, manifest, row.get("stage"), profile, role=row["operation_kind"] == "role")
    size = estimated_input if estimated_input is not None else accounting.input_size(body)
    if size.window + profile.output_limit > context_limit(body, profile):
        raise ContractError("context_capacity_exceeded")
    return size.reservation, stage


def _reserve(gateway, body, manifest, stage, limits, totals, size, output):
    if totals["input"] + size > 2**63 - 1 or totals["output"] + output > 2**63 - 1:
        raise ContractError("run_token_usage_overflow")
    budget = cost_budget.active(manifest)
    if budget is None:
        ceiling = gateway.total_input_ceiling
        if ceiling is None:
            ceiling = limits.max_total_input_tokens
        if totals["input"] + size > ceiling or totals["output"] + output > limits.max_total_output_tokens:
            raise ContractError("run_token_budget_exceeded")
        return None, None
    cost = cost_budget.request_reservation(budget, body, size, output)
    ceiling = cost_budget.stage_ceiling(budget, stage, gateway.cost_limit_microusd)
    return cost, ceiling - cost


def submit(gateway, phase, profile, request, manifest, *, limits, totals, guard, estimated_input):
    row, body = phase.invocation, request[0]
    size = None
    try:
        size, stage = _prepare(phase, profile, manifest, request, estimated_input)
        cost, remaining = _reserve(gateway, body, manifest, stage, limits, totals, size, profile.output_limit)
        provider = gateway.provider_factory(profile)
    except AccessDenied:
        raise
    except ProviderFault as fault:
        gateway._fault(row, fault, "provider_initialization", phase=phase)
    except (ContractError, RunFailure) as error:
        if error.code == "run_token_budget_exceeded" and size is not None:
            phase.transition("validation_failed", input_tokens=size)
        gateway._fail(row, error.code, status="validation_failed", phase=phase)

    # A budget refusal rolls back the submission. Keep the original request
    # available for that outcome without a second write on successful dispatch.
    dispatch = phase.for_submission() if cost is not None else phase
    dispatch.remaining_before_submit = remaining
    identity = str(row["invocation_id"])
    try:
        with publishing("model_submit", identity, checkpoint=True):
            accounting.submit(dispatch, row, profile.output_limit, cost, size)
            sent = dispatch.commit(guard=guard)
    except RunFailure as error:
        if error.code != "run_cost_budget_exceeded":
            raise
        phase.transition("validation_failed", input_tokens=size, required_microusd=cost)
        gateway._fail(row, error.code, status="validation_failed", phase=phase)
    try:
        reply = provider.submit(body, client_request_id=identity)
    except ProviderFault as fault:
        gateway._fault(sent, fault, "submit")
    return sent, provider, reply


def invoke_tools(gateway, root, profile, contract, *, limits, totals, guard, manifest_snapshot):
    journal = gateway.journal
    if root["status"] in ("failed", "validation_failed", "outcome_unknown"):
        gateway._fail(root, "invocation_requires_new_attempt_or_reconciliation", status=root["status"])
    if root["status"] == "response_completed":
        response = json.loads(journal.last_response(root))
        text = gateway._output_text(
            root, response, web_search=quick_search(contract, root["stage"], profile.provider)
        )
        if sections.applies(root["stage"], manifest_snapshot):
            text = sections.restore(journal, root, text)
        return text, None
    if gateway.source_corpus is None:
        raise ContractError("source_tool_corpus_missing")
    if contract["version"] == RESEARCH_TOOLS:
        return invoke(
            gateway,
            root,
            profile,
            contract,
            limits=limits,
            totals=totals,
            guard=guard,
            manifest_snapshot=manifest_snapshot,
        )

    start_turn, prefix_receipts = continuation(journal, root)
    original, original_record = journal.execution.take_first_start(root) or journal.request_snapshot(root)
    allowed_choices = {"auto"}
    if (
        start_turn == contract["max_model_turns"] - 1
        and contract.get("final_turn") == "structured_without_tools"
    ):
        allowed_choices.add("none")
    conversation = deepcopy(original["input"])
    history = model_turns.EventHistory(journal, root, original_record, prefix_receipts)
    contract, editor = edits.prepare(journal, root, original, contract, manifest_snapshot)

    turns = ModelTurns(
        gateway,
        root,
        profile,
        limits=limits,
        totals=totals,
        guard=guard,
        manifest=manifest_snapshot,
        original_record=original_record,
    )
    call_ids = {record["data"]["call_id"] for record in prefix_receipts}
    call_index = len(prefix_receipts)
    for index in range(start_turn, contract["max_model_turns"]):
        guard()
        body = deepcopy(original)
        body["input"] = deepcopy(conversation)
        body["metadata"]["podgen_invocation_id"] = str(uuid5(root["invocation_id"], f"source-turn:{index}"))
        body["metadata"]["podgen_source_turn"] = str(index)
        final_turn = (
            index == contract["max_model_turns"] - 1
            and contract.get("final_turn") == "structured_without_tools"
        )
        if final_turn:
            body["tool_choice"] = "none"
        from podgen.runtime.models.research_cache_layout import mark_turn

        mark_turn(body)
        response = turns.invoke(index, body)
        calls = parse_tool_calls(response)
        if final_turn and calls:
            gateway._fail(root, "tool_call_after_tools_closed", status="validation_failed")
        if not calls:
            text = gateway._output_text(root, response)
            if index + 1 < contract["max_model_turns"] and (
                followup := edits.followup(editor, root["stage"], text, conversation)
            ):
                append_response(conversation, response, profile.provider)
                conversation.append(followup)
                continue
            return text, turns.finish()
        if call_index + len(calls) > contract["max_tool_calls"]:
            gateway._fail(root, "source_tool_call_limit_exceeded", status="validation_failed")
        if profile.provider == "anthropic":
            if not isinstance(response.get("anthropic_content"), list):
                raise ContractError("anthropic_tool_continuation_missing")
            conversation.append(
                dict(type="anthropic_assistant", content=deepcopy(response["anthropic_content"]))
            )
        else:
            conversation.extend(deepcopy(response["output"]))
        for call in calls:
            if call["call_id"] in call_ids:
                raise ContractError("duplicate_provider_tool_call_id")
            call_ids.add(call["call_id"])
            result = execute_tool(
                journal,
                root,
                gateway.source_corpus,
                contract,
                call,
                call_index,
                turns.last,
                guard,
                history,
                editor=editor,
            )
            conversation.append(
                dict(
                    type="function_call_output",
                    call_id=call["call_id"],
                    output=json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                    **({"is_error": True} if profile.provider == "anthropic" and "error" in result else {}),
                )
            )
            call_index += 1
    gateway._fail(root, "source_tool_turn_limit_exceeded", status="validation_failed")
