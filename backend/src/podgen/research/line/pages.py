"""One research pass. Keep URL windows in the journal and issue continuation links to the model."""

import json

from podgen.research.hosted.material import http_url
from podgen.research.instructions import text as research_text


def read_arguments(call, pages):
    """References are scoped to the already delivered pages of this pass."""
    try:
        args = json.loads(call.get("arguments") or "")
    except (ValueError, TypeError):
        return None, 0
    if not isinstance(args, dict) or set(args) != {"ref"} or not isinstance(args["ref"], str):
        return None, 0
    ref = args["ref"]
    if ref in pages:
        return pages[ref]
    return (ref, 0) if http_url(ref) else (None, 0)


def read_batch(reader, calls, pages, window):
    arguments = [read_arguments(call, pages) for call in calls]
    requests = [(url, start) for url, start in arguments if url]
    results = iter(reader.read_many(requests, window))
    outputs = []
    for call, (url, _) in zip(calls, arguments, strict=True):
        result = (
            next(results) if url else dict(status="invalid_arguments", error=research_text("line", "error"))
        )
        outputs.append(dict(call_id=call["call_id"], url=url, result=result))
    return outputs


def deliver(tools, pages, turn):
    items = []
    for position, row in enumerate(tools["outputs"], 1):
        raw = row["result"]
        visible = {k: v for k, v in raw.items() if k not in ("start", "end", "length", "next_start")}
        if raw.get("next_start") is not None:
            ref = f"U{turn + 1}.{position}"
            pages[ref] = (row["url"], raw["next_start"])
            visible["next"] = ref
        items.append(
            dict(
                type="function_call_output",
                call_id=row["call_id"],
                output=json.dumps(visible, ensure_ascii=False),
            )
        )
    return items
