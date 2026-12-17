"""Durable tool orchestration around the model submission."""

import json
from copy import deepcopy
from uuid import uuid5

from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial import model_turns
from podgen.runtime.editorial.invocation.tool_execution import execute_tool, parse_tool_calls


def invoke_tools(gateway, root, profile, contract, *, limits, totals, guard, manifest_snapshot=None):
    journal = gateway.journal
    if root["status"] in ("failed", "validation_failed", "outcome_unknown"):
        gateway._fail(root, "invocation_requires_new_attempt_or_reconciliation", status=root["status"])
    if root["status"] == "response_completed":
        from podgen.runtime.requests.source_tool_contract import quick_search

        response = json.loads(journal.last_response(root))
        return gateway._output_text(
            root, response, web_search=quick_search(contract, root["stage"], profile.provider)
        ), None
    if gateway.source_corpus is None:
        raise ContractError("source_tool_corpus_missing")
    if contract["version"] in ("frozen-corpus-tools/7", "frozen-corpus-tools/8"):
        from podgen.runtime.editorial.invocation.research_tool_gateway import invoke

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
    from podgen.runtime.editorial.source_tool_recovery import continuation, turn_input_policy

    start_turn, prefix_receipts = continuation(journal, root)
    manifest_snapshot = (
        manifest_snapshot if manifest_snapshot is not None else journal.manifest(root["run_id"])
    )
    input_policy = turn_input_policy(journal, root, manifest=manifest_snapshot)
    original, original_record = journal.execution.take_first_start(root) or journal.request_snapshot(root)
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
    from .turns import ModelTurns

    turns = ModelTurns(
        gateway,
        root,
        profile,
        limits=limits,
        totals=totals,
        guard=guard,
        manifest=manifest_snapshot,
        input_policy=input_policy,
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
                journal, root, gateway.source_corpus, contract, call, call_index, turns.last, guard, history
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
