"""Serialize synthetic work using the author form offered by this specific request."""

import json

from podgen.runtime.models.contracts import WireReply


def author_response(body, output):
    if set(body["text"]["format"]["schema"].get("properties", {})) == {"result"}:
        output = {"result": output}
    return json.dumps(output, ensure_ascii=False)


def read_work(body, text):
    data = json.loads(text)
    return (
        data["result"] if set(body["text"]["format"]["schema"].get("properties", {})) == {"result"} else data
    )


def script_calls(body, actions):
    calls = [
        dict(type="tool_use", id=f"edit_{body['metadata']['podgen_source_turn']}_{i}", name=name, input=args)
        for i, (name, args) in enumerate(actions)
    ]
    return WireReply(
        json.dumps(
            dict(
                id="resp_edits",
                status="completed",
                model=body["model"],
                metadata=body["metadata"],
                output=[
                    dict(
                        type="function_call",
                        call_id=c["id"],
                        name=c["name"],
                        arguments=json.dumps(c["input"]),
                    )
                    for c in calls
                ],
                anthropic_content=calls,
                usage=dict(input_tokens=100, output_tokens=100),
            )
        ).encode()
    )
