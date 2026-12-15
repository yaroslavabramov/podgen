"""Durable tool orchestration around the ordinary counted, guarded provider submission."""

import json
from copy import deepcopy
from uuid import uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError, RunFailure
from podgen.runtime.evaluation import model_turns
from podgen.runtime.evaluation.invocation.tool_execution import account_usage, execute_tool, parse_tool_calls
from podgen.runtime.models.contracts import WireReply


def invoke_tools(gateway, root, profile, contract, *, limits, totals, guard, manifest_snapshot=None):
    if contract["version"] in ("frozen-corpus-tools/7", "frozen-corpus-tools/8"):
        from podgen.runtime.evaluation.invocation.research_tool_gateway import invoke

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
    journal = gateway.journal
    if root["status"] in ("failed", "validation_failed", "outcome_unknown"):
        gateway._fail(root, "invocation_requires_new_attempt_or_reconciliation", status=root["status"])
    if gateway.source_corpus is None:
        raise ContractError("source_tool_corpus_missing")
    from podgen.runtime.evaluation.source_tool_recovery import continuation, turn_input_policy

    start_turn, prefix_receipts = continuation(journal, root)
    manifest_snapshot = (
        manifest_snapshot if manifest_snapshot is not None else journal.manifest(root["run_id"])
    )
    input_policy = turn_input_policy(journal, root, manifest=manifest_snapshot)
    original = journal.request(root)
    original_record = journal.read(
        RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"])
    )
    allowed_choices = {"auto"}
    if (
        start_turn == contract["max_model_turns"] - 1
        and contract.get("final_turn") == "structured_without_tools"
    ):
        allowed_choices.add("none")
    if original.get("tools") != contract["definitions"] or original.get("tool_choice") not in allowed_choices:
        raise Conflict("source_tool_request_contract_changed")
    conversation = deepcopy(original["input"])
    history = model_turns.EventHistory(journal, root)
    from podgen.runtime.evaluation.turn_ledger import TurnLedger

    ledger = TurnLedger(journal, root, profile.output_limit, history)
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
        turn_journal = model_turns.TurnJournal(journal, root, index, history=history, ledger=ledger)
        turn, prepared_phase, request_snapshot = turn_journal.stage_prepare(
            body,
            original_record=original_record,
            admission_refs=getattr(guard, "admission_refs", lambda: [])(),
        )
        # Current turn is not included twice when resuming an already submitted step.
        prior = ledger.before(index)
        physical = type(gateway)(
            turn_journal,
            gateway.provider_factory,
            sleep=gateway.sleep,
            poll_seconds=gateway.poll_seconds,
            total_input_ceiling=gateway.total_input_ceiling,
            cost_limit_microusd=gateway.cost_limit_microusd,
        )
        try:
            response = physical.invoke_once(
                turn,
                profile,
                limits=limits,
                totals=dict(
                    input=totals["input"] + prior["input"], output=totals["output"] + prior["output"]
                ),
                guard=guard,
                full_response=True,
                prepared_phase=prepared_phase,
                request_snapshot=request_snapshot,
                manifest_snapshot=manifest_snapshot,
                input_limits=input_policy.get(index, input_policy[None]),
            )
        except RunFailure as error:
            account_usage(journal, root, profile, history, ledger=ledger)
            current = model_turns.rows(journal, root)[-1]
            journal.transition(root, current["status"])
            raise RunFailure(error.code, run_id=root["run_id"], invocation_id=root["invocation_id"]) from None
        usage = account_usage(journal, root, profile, history, ledger=ledger)
        calls = parse_tool_calls(response)
        if final_turn and calls:
            gateway._fail(root, "tool_call_after_tools_closed", status="validation_failed")
        if not calls:
            text = gateway._output_text(root, response)
            final = deepcopy(response)
            final["metadata"] = original["metadata"]
            final["usage"] = dict(
                input_tokens=usage["input"], output_tokens=None if usage["unknown"] else usage["known_output"]
            )
            existing = history.of_kind("source_tools_final_response")
            phase = journal.publication(root)
            if not existing:
                phase.event(
                    "source_tools_final_response",
                    reply=WireReply(json.dumps(final, ensure_ascii=False, allow_nan=False).encode()),
                    data=dict(
                        provider_response_id=final["id"], turn_index=index, turn_id=str(turn["invocation_id"])
                    ),
                )
            phase.transition(
                "response_completed",
                provider_id=final["id"],
                input_tokens=usage["input"],
                output_tokens=None if usage["unknown"] else usage["known_output"],
            )
            phase.commit()
            return text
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
                journal, root, gateway.source_corpus, contract, call, call_index, index, guard, history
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
