"""The event stream the Messages API sends for a complete message."""

import json

import httpx2


def events(message):
    usage = message["usage"]
    opening = dict(usage, output_tokens=1)
    opening.pop("iterations", None)
    yield dict(
        type="message_start",
        message=dict(message, content=[], stop_reason=None, stop_sequence=None, usage=opening),
    )
    yield dict(type="ping")
    for index, block in enumerate(message["content"]):
        kind = block["type"]
        if kind == "text":
            start = dict(block, text="")
            text = block["text"]
            deltas = [dict(type="text_delta", text=part) for part in (text[:5], text[5:])]
        elif kind == "thinking":
            start = dict(type="thinking", thinking="", signature="")
            deltas = [dict(type="thinking_delta", thinking=block["thinking"])]
            deltas.append(dict(type="signature_delta", signature=block.get("signature", "signed")))
        elif kind == "tool_use":
            start = dict(block, input={})
            raw = json.dumps(block["input"], ensure_ascii=False)
            deltas = [dict(type="input_json_delta", partial_json=part) for part in ("", raw[:4], raw[4:])]
        elif kind == "compaction":
            start = dict(type="compaction", content=None)
            deltas = [dict(block, type="compaction_delta")]
        else:
            raise AssertionError(kind)
        yield dict(type="content_block_start", index=index, content_block=start)
        for delta in deltas:
            yield dict(type="content_block_delta", index=index, delta=delta)
        yield dict(type="content_block_stop", index=index)
    yield dict(
        type="message_delta",
        delta=dict(stop_reason=message["stop_reason"], stop_sequence=None),
        usage=usage,
    )
    yield dict(type="message_stop")


def encode(items):
    return b"".join(
        f"event: {item['type']}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n".encode() for item in items
    )


def streamed(message, *, headers=None):
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream", **(headers or {})},
        content=encode(events(message)),
    )
