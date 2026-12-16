"""Accounting, validation and execution shared by frozen and research tools."""

import hashlib
import json
from functools import partial

from jsonschema import Draft202012Validator, ValidationError

from podgen.domain.canonical import load_unique_json
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError, RunFailure
from podgen.runtime.evaluation import model_turns


def account_usage(journal, root, profile, history, *, ledger=None):
    value = (
        ledger.usage()
        if ledger is not None
        else model_turns.usage(journal, root, profile.output_limit, history=history)
    )
    if value["input"] > 2**63 - 1 or value["known_output"] > 2**63 - 1:
        phase = journal.publication(root)
        phase.event("failure", data=dict(code="run_token_usage_overflow", status="validation_failed"))
        phase.transition("validation_failed")
        phase.commit()
        raise RunFailure(
            "run_token_usage_overflow", run_id=root["run_id"], invocation_id=root["invocation_id"]
        )
    if ledger is None or ledger.needs_reconciliation:
        model_turns.aggregate(journal, root, value, "tool_running")
        if ledger is not None:
            ledger.needs_reconciliation = False
    return value


def parse_tool_calls(response, *, web_search=False):
    output = response.get("output")
    if not isinstance(output, list):
        raise ContractError("provider_output_missing")
    calls = []
    for item in output:
        if not isinstance(item, dict):
            raise ContractError("provider_malformed_output")
        if item.get("type") == "function_call":
            if not all(
                isinstance(item.get(key), str) and item[key] for key in ("call_id", "name", "arguments")
            ):
                raise ContractError("provider_malformed_tool_call")
            from podgen.persistence.execution.provider_calls import valid_identifier

            if not valid_identifier(item["call_id"], max_bytes=512) or not valid_identifier(
                item["name"], max_bytes=256
            ):
                raise ContractError("provider_malformed_tool_call")
            if item.get("status") not in (None, "completed"):
                raise ContractError("provider_tool_call_incomplete")
            calls.append(item)
        elif item.get("type") == "message":
            if item.get("role") != "assistant" or item.get("status") not in (None, "completed"):
                raise ContractError("provider_malformed_tool_message")
            contents = item.get("content")
            if not isinstance(contents, list) or any(not isinstance(content, dict) for content in contents):
                raise ContractError("provider_malformed_content")
            if any(content.get("type") == "refusal" for content in contents):
                raise ContractError("provider_refused")
        elif item.get("type") == "web_search_call" and web_search:
            # The research loop has already recorded and validated this native output.
            continue
        elif item.get("type") not in ("message", "reasoning"):
            raise ContractError("unexpected_provider_tool_or_output")
    if len({call["call_id"] for call in calls}) != len(calls):
        raise ContractError("duplicate_provider_tool_call_id")
    return calls


def execute_tool(journal, root, corpus, contract, call, index, turn, guard, history):
    saved = history.for_call("source_tool_result", index)
    if saved:
        data = saved[0]["data"]
        if (
            data["call_id"] != call["call_id"]
            or data["name"] != call["name"]
            or data["raw_arguments"] != call["arguments"]
        ):
            raise Conflict("source_tool_call_changed")
        projection = getattr(corpus, "model_result", None)
        return projection(data["name"], data["result"]) if projection else data["result"]
    try:
        arguments = load_unique_json(call["arguments"])
    except ValueError:
        arguments = None
    data = dict(
        turn_index=turn,
        call_index=index,
        read_id=f"E{index + 1}",
        call_id=call["call_id"],
        name=call["name"],
        raw_arguments=call["arguments"],
        arguments=arguments,
    )
    provider_event = journal.execution.provider_receipt(root["run_id"], root["invocation_id"], turn)
    if provider_event is None:
        provider_events = history.of_kind("provider_response")
        provider_event = next(
            (row for row in reversed(provider_events) if row["data"].get("source_turn_index") == turn), None
        )
    if provider_event is None:
        raise ContractError("source_tool_provider_response_missing")
    from podgen.runtime.evaluation.provider_evidence import adopt_response

    adopted_provider = adopt_response(journal, root, provider_event)
    data.update(
        provider_response_ref=RuntimeRef(
            record_kind="tool_execution", record_id=provider_event["_record_id"]
        ).model_dump(mode="json"),
        arguments_hash=hashlib.sha256(call["arguments"].encode()).hexdigest(),
    )
    if adopted_provider is not None:
        data["provider_entry_id"] = str(adopted_provider)
    if call.get("decision_entry_id"):
        data["decision_entry_id"] = call["decision_entry_id"]
    intents = history.for_call("source_tool_call", index)
    durable_intent = call["name"] in ("request_source", "request_research", "save_working_state")
    if not intents and durable_intent:
        phase = journal.publication(root)
        phase.event("source_tool_call", data=data, history=history)
        phase.commit(guard=guard)
    elif intents:
        saved_data = intents[0]["data"]
        expected = (
            data
            if intents[0].get("journal_version")
            else {
                key: value
                for key, value in data.items()
                if key not in ("provider_response_ref", "arguments_hash")
            }
        )
        if saved_data != expected:
            raise Conflict("source_tool_call_changed")
    definition = next((tool for tool in contract["definitions"] if tool.get("name") == call["name"]), None)
    if definition is None:
        result = dict(error="unknown_source_tool")
    else:
        try:
            Draft202012Validator(definition["parameters"]).validate(arguments)
        except ValidationError:
            result = dict(error="invalid_source_tool_arguments")
        else:
            execute = corpus.execute
            if intents or not durable_intent:
                guarded = getattr(corpus, "execute_guarded", None)
                if guarded is None:
                    guard()
                else:
                    execute = partial(guarded, guard=guard)
            from podgen.retrieval import RetrievalUnavailable

            try:
                result = execute(
                    call["name"],
                    arguments,
                    read_id=data["read_id"],
                    max_read_chars=contract.get("max_read_chars", 2400),
                    **(
                        {"default_read_chars": contract["default_read_chars"]}
                        if "default_read_chars" in contract
                        else {}
                    ),
                )
            except RetrievalUnavailable as error:
                # Keep the physical response and unfinished tool intent resumable; never re-submit it.
                journal.event(root, "source_search_unavailable", data=dict(call_index=index, code=str(error)))
                raise RunFailure(
                    str(error), run_id=root["run_id"], invocation_id=root["invocation_id"]
                ) from None
            except (AccessDenied, Conflict):
                raise
            except ContractError as error:
                # Our own tool code failed, not the model: keep the saved response and the unfinished
                # call resumable, so a corrected rerun executes only this call again.
                journal.event(
                    root, "source_tool_execution_failed", data=dict(call_index=index, code=error.code)
                )
                raise RunFailure(
                    error.code, run_id=root["run_id"], invocation_id=root["invocation_id"]
                ) from None

    if (
        isinstance(result, dict)
        and result.get("status") == "pending"
        and call["name"] in ("request_source", "request_research")
    ):
        from podgen.runtime.models.tool_result_publication import bind_material_result

        # A prepared handoff introduces immutable child refs. Bind them before
        # its private checkpoint; capture never depends on dispatch permission.
        bind_material_result(journal, root, call["name"], result)
        journal.event(root, "source_material_pending", data=dict(data, result=result))
        raise RunFailure(
            "source_material_handoff_pending", run_id=root["run_id"], invocation_id=root["invocation_id"]
        )
    if not isinstance(result, dict):
        raise ContractError("invalid_source_tool_result")
    if "passage" in result and (
        "error" in result
        or call["name"] != "read_source"
        or result["passage"].get("read_id") != data["read_id"]
    ):
        raise ContractError("source_tool_read_binding_mismatch")
    if "material_passage" in result and (
        "error" in result
        or call["name"] not in ("read_material", "read_research_result")
        or result["material_passage"].get("read_id") != "R" + data["read_id"].removeprefix("E")
    ):
        raise ContractError("material_tool_read_binding_mismatch")
    diagnostics = getattr(corpus, "last_search_diagnostics", None)
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    from podgen.runtime.models.tool_result_publication import prepare_result

    phase, _ = prepare_result(
        journal,
        root,
        data,
        result,
        history=history,
        diagnostics=diagnostics,
        record_call=not durable_intent and not intents,
        search_delivery=getattr(corpus, "last_search_delivery", None),
    )
    phase.commit()
    projection = getattr(corpus, "model_result", None)
    return projection(call["name"], result) if projection else result
