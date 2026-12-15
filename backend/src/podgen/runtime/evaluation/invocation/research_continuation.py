"""Route explicit structured research requests back into the same unfinished role."""

import json
from copy import deepcopy

from podgen.domain.canonical import digest
from podgen.runtime.evaluation.invocation.tool_execution import execute_tool
from podgen.runtime.models.research_binding import structured_call as structured_call
from podgen.runtime.models.research_binding import structured_requests as structured_requests


def append_response(conversation, response, provider):
    if provider == "anthropic":
        conversation.append(dict(type="anthropic_assistant", content=deepcopy(response["anthropic_content"])))
    else:
        conversation.extend(deepcopy(response["output"]))


def resolve_structured(
    requests,
    gateway,
    root,
    proxy,
    contract,
    history,
    conversation,
    response,
    profile,
    call_index,
    turn,
    guard,
    *,
    runtime_texts=None,
):
    from podgen.writing.prompts.research_runtime import legacy

    runtime_texts = runtime_texts if runtime_texts is not None else legacy()

    calls = [
        structured_call(request, turn, position, anchored=proxy.anchored)
        for position, request in enumerate(requests)
    ]
    event = history.provider_response(turn)
    from podgen.runtime.evaluation.provider_evidence import register_structured

    decision_entry = register_structured(gateway.journal, root, event, requests, calls, turn, history)
    if decision_entry is not None:
        calls = [dict(call, decision_entry_id=str(decision_entry)) for call in calls]
    results = []
    for request, call in zip(requests, calls, strict=True):
        result = execute_tool(gateway.journal, root, proxy, contract, call, call_index, turn, guard, history)
        results.append(dict(request=request, result=result))
        if not any(
            row["data"].get("turn_index") == turn and row["data"].get("request_hash") == digest(request)
            for row in history.of_kind("source_structured_material_request")
        ):
            ref = gateway.journal.event(
                root,
                "source_structured_material_request",
                data=dict(
                    turn_index=turn, request_hash=digest(request), request=request, call_index=call_index
                ),
            )
            history.appended(
                ref,
                "source_structured_material_request",
                data=dict(turn_index=turn, request_hash=digest(request)),
            )
        call_index += 1
    append_response(conversation, response, profile.provider)
    conversation.append(
        dict(
            role="user",
            content=[
                dict(
                    type="input_text",
                    text=json.dumps(
                        dict(
                            material_request_resolutions=results,
                            runtime_continuation=runtime_texts["structured"],
                        ),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                )
            ],
        )
    )
    return call_index
