"""Execute and journal calls shared by the writing loops for both source types."""

import hashlib
import json
from functools import partial

from jsonschema import Draft202012Validator, ValidationError

from podgen.domain.canonical import load_unique_json
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError, RunFailure
from podgen.persistence.private_journal.contracts import operation_id
from podgen.runtime.editorial.attempts import MaterialPending
from podgen.runtime.models import reading_view
from podgen.runtime.models.read_navigation import unknown_reference
from podgen.writing.revision.session import SESSION_TOOLS as SCRIPT_TOOLS


def execute_tool(journal, root, corpus, contract, call, index, step, guard, history, *, editor=None):
    turn = step["turn_index"]
    page_size = contract.get("default_read_chars", 2400)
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
        visible, _ = reading_view.project(data["name"], data["result"], index, page_size)
        result = projection(data["name"], visible) if projection else visible
        return editor.feedback(data["name"], result) if editor is not None else result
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
    provider_ref = RuntimeRef(record_kind="tool_execution", record_id=step["response_record_id"])
    data.update(
        provider_response_ref=provider_ref.model_dump(mode="json"),
        arguments_hash=hashlib.sha256(call["arguments"].encode()).hexdigest(),
    )
    intents = history.for_call("source_tool_call", index)
    durable_intent = call["name"] in ("request_source", "request_research", "save_working_state")
    if not intents and durable_intent:
        phase = journal.publication(root)

        phase.turn_index = turn
        phase.kind = "tool_intent"
        phase.operation_id = operation_id(
            phase.step_id, "tool", str(provider_ref.record_id), call["call_id"], data["arguments_hash"]
        )
        phase.event("source_tool_call", data=data, history=history)
        phase.commit(guard=guard)
    elif intents:
        if intents[0]["data"] != data:
            raise Conflict("source_tool_call_changed")
    resolved = None
    definition = next((tool for tool in contract["definitions"] if tool.get("name") == call["name"]), None)
    if definition is None:
        result = dict(error="unknown_source_tool")
    else:
        try:
            Draft202012Validator(definition["parameters"]).validate(arguments)
        except ValidationError:
            result = dict(
                error="invalid_script_edit_arguments"
                if call["name"] in SCRIPT_TOOLS
                else "invalid_source_tool_arguments"
            )
        else:
            if editor is not None and call["name"] in SCRIPT_TOOLS:
                guard()
                result = publish_result(
                    journal,
                    root,
                    corpus,
                    data,
                    editor.execute(call["name"], arguments, turn=turn),
                    history,
                    record_call=not intents,
                    page_size=page_size,
                )
                return editor.feedback(call["name"], result)
            execute = corpus.execute
            if intents or not durable_intent:
                guarded = getattr(corpus, "execute_guarded", None)
                if guarded is None:
                    guard()
                else:
                    execute = partial(guarded, guard=guard)
            from podgen.retrieval import RetrievalUnavailable

            try:
                resolved = history.reading.resolve(call["name"], arguments, turn)
                result = (
                    unknown_reference(call["name"])
                    if resolved is None
                    else execute(
                        "search_sources" if call["name"] == "continue_search" else call["name"],
                        resolved,
                        read_id=data["read_id"],
                        max_read_chars=contract.get("max_read_chars", 2400),
                        **(
                            {"default_read_chars": contract["default_read_chars"]}
                            if "default_read_chars" in contract
                            else {}
                        ),
                    )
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
        raise MaterialPending(root, result)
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
    return publish_result(
        journal,
        root,
        corpus,
        data,
        result,
        history,
        record_call=not durable_intent and not intents,
        page_size=page_size,
        resolved=resolved,
    )


def publish_result(journal, root, corpus, data, result, history, *, record_call, page_size, resolved=None):
    diagnostics = getattr(corpus, "last_search_diagnostics", None) if resolved is not None else None
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    from podgen.runtime.models.tool_result_publication import prepare_result

    visible, links = reading_view.project(
        data["name"], result, data["call_index"], page_size, search=resolved
    )
    phase, _ = prepare_result(
        journal,
        root,
        data,
        result,
        history=history,
        diagnostics=diagnostics,
        reading_links=links,
        record_call=record_call,
        search_delivery=getattr(corpus, "last_search_delivery", None) if resolved is not None else None,
    )
    phase.commit()
    projection = getattr(corpus, "model_result", None)
    return projection(data["name"], visible) if projection else visible
