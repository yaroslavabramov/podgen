"""Bounded private byte-range delivery from a server-resolved audio binding."""

import re
from contextlib import closing
from functools import partial
from itertools import chain
from secrets import token_hex

from starlette.responses import Response, StreamingResponse

from podgen.domain.errors import ContractError
from podgen.persistence.media_blocks import verified_ranges
from podgen.persistence.media_integrity import cached_hashes, restore_hashes
from podgen.persistence.read_authorization import read_operation

MAX_RANGES = 16


def _ranges(value, size):
    unit, _, items = value.partition("=")
    if unit.strip().lower() != "bytes" or items.count(",") >= MAX_RANGES:
        raise ValueError
    spans = []
    for item in items.split(","):
        match = re.fullmatch(r"([0-9]*)-([0-9]*)", item.strip())
        if not match or not any(match.groups()):
            raise ValueError
        left, right = match.groups()
        start = int(left) if left else max(0, size - int(right))
        stop = min(size, int(right) + 1) if left and right else size
        if start < size and start < stop:
            spans.append((start, stop))
    if not spans:
        raise IndexError
    merged = []
    for start, stop in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(stop, merged[-1][1]))
        else:
            merged.append((start, stop))
    return merged


def _verified(source, hashes, parts, ending):
    try:
        yield from _parts(source, hashes, parts, ending)
    finally:
        source.graph.clear()


def _parts(source, hashes, parts, ending):
    spans = [(start, stop) for _, start, stop in parts]
    chunks = verified_ranges(source.repo.objects, source.project, source.blob, hashes, spans)
    with closing(chunks):
        for index, position, data in chunks:
            prefix, start, stop = parts[index]
            source.authorize()
            yield (prefix if position == start else b"") + data
            if ending and position + len(data) == stop:
                yield b"\r\n"
    if ending:
        yield ending


class _AudioResponse(StreamingResponse):
    def __init__(self, chunks, **options):
        # Fetch and verify the first block before committing status and headers.
        self.chunks = chunks
        super().__init__(chain([next(chunks)], chunks), **options)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.chunks.close()


def serve(request, source, *, filename=None):
    with read_operation(source.repo):
        deliver = prepare(request, source, filename=filename)
    return deliver()


def prepare(request, source, *, filename=None):
    """Bind headers and hashes with the caller's metadata. Deliver only after leaving its snapshot."""
    blob = source.blob
    size, media_type = blob.byte_length, blob.media_type
    if not re.fullmatch(r"audio/[a-zA-Z0-9.+-]+", media_type):
        raise ContractError("invalid_audio_binding")
    headers = {
        "Accept-Ranges": "bytes",
        "ETag": f'"{blob.sha256}"',
        "Cache-Control": "private, no-store",
        "Content-Disposition": f'attachment; filename="{filename}"' if filename else "inline",
    }
    source.authorize()
    status, spans = 200, [(0, size)]
    value = request.headers.get("range")
    if value is not None and request.headers.get("if-range", headers["ETag"]) == headers["ETag"]:
        try:
            spans = _ranges(value, size)
        except ValueError:
            return partial(Response, status_code=400, headers=headers)
        except IndexError:
            return partial(Response, status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        status = 206
    parts, ending = [], b""
    if len(spans) == 1:
        start, stop = spans[0]
        parts.append((b"", start, stop))
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
        length = stop - start
    else:
        boundary = token_hex(16)
        ending = f"--{boundary}--\r\n".encode()
        length = len(ending)
        for start, stop in spans:
            prefix = (
                f"--{boundary}\r\nContent-Type: {media_type}\r\n"
                f"Content-Range: bytes {start}-{stop - 1}/{size}\r\n\r\n"
            ).encode()
            parts.append((prefix, start, stop))
            length += len(prefix) + stop - start + 2
        media_type = f"multipart/byteranges; boundary={boundary}"
    headers["Content-Length"] = str(length)
    options = dict(status_code=status, headers=headers, media_type=media_type)
    if request.method == "HEAD" or not size:
        return partial(_head, source, options)
    hashes = cached_hashes(source.repo, source.project, blob)
    return partial(_stream, source, hashes, parts, ending, options)


def _head(source, options):
    source.repo.objects.check_available(source.project, source.blob)
    source.authorize()
    return Response(**options)


def _stream(source, hashes, parts, ending, options):
    if hashes is None:
        hashes = restore_hashes(source.repo, source.project, source.blob, reauthorize=source.authorize)
    return _AudioResponse(_verified(source, hashes, parts, ending), **options)
