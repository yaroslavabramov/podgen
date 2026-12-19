"""Resolve one exact source binding before returning a passage or its length."""

from podgen.domain.errors import ContractError
from podgen.persistence.source_reading import read_sources
from podgen.writing.source_catalog import MAX_EXPLICIT_CHARS

PAGE_CHARS = 2400


def read_source(doc, args, read_id, max_read_chars, default_read_chars):
    with read_sources([doc]):
        length = len(doc.text)
        stop = length if args.end is None else args.end
        if not 0 <= args.start < stop <= length:
            return {"error": "invalid_source_range", "source_length": length}
        if type(max_read_chars) is not int or not PAGE_CHARS <= max_read_chars <= MAX_EXPLICIT_CHARS:
            raise ContractError("invalid_source_tool_read_budget")
        if type(default_read_chars) is not int or not PAGE_CHARS <= default_read_chars <= max_read_chars:
            raise ContractError("invalid_source_tool_default_read_budget")
        page_size = default_read_chars if args.end is None else max_read_chars
        end = min(stop, args.start + page_size)
        return dict(
            passage=dict(
                read_id=read_id,
                source_id=args.source_id,
                source=doc.title,
                start=args.start,
                end=end,
                text=doc.text[args.start : end],
            ),
            source_length=length,
            **({"read_limit": stop} if args.end is not None and end < stop else {}),
            next_start=end if end < stop else None,
        )
