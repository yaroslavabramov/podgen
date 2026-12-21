"""Lossless task history, separate from the provider transcript used for replay."""

import json

PAGE = 9600


def text_page(text, start, end):
    length = len(text)
    stop = min(length, start + PAGE) if end is None else end
    if not 0 <= start < stop <= length or stop - start > PAGE:
        return dict(error="invalid_history_range", length=length)
    return dict(
        text=text[start:stop],
        start=start,
        end=stop,
        length=length,
        next_start=stop if stop < length else None,
    )


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def tool_result(data):
    return dict(
        action=data["name"],
        arguments=data["arguments"] if data["arguments"] is not None else data["raw_arguments"],
        result=data["result"],
    )
