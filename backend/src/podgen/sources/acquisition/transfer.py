"""Bounded in-flight HTTP transfers. Only complete, consistent bodies leave this module."""

import asyncio
import io
import re
from contextlib import asynccontextmanager
from email.utils import parsedate_to_datetime

import httpx

from podgen.domain.dispatch import before_external
from podgen.sources.body import ByteLimitExceeded as ByteLimitExceeded

# Bound slow trickles even when individual reads keep making progress.
MAX_TRANSFER_SECONDS = 300
MAX_IDLE_SECONDS = 15
MAX_HEADER_SECONDS = 12


class IncompleteTransfer(ValueError):
    pass


def validator(headers):
    """If-Range requires a strong validator. A weak ETag precludes a date fallback."""
    tag = headers.get("etag")
    if tag is not None:
        return ("etag", tag) if re.fullmatch(r'"[!#-~]*"', tag) else None
    modified = headers.get("last-modified")
    if modified and "date" in headers:
        try:
            age = parsedate_to_datetime(headers["date"]) - parsedate_to_datetime(modified)
        except (ValueError, TypeError, OverflowError):
            return None
        if age.total_seconds() >= 60:
            return "last-modified", modified
    return None


async def consume(response, output, maximum, idle):
    async with asyncio.timeout(idle) as timer:
        async for chunk in response.aiter_raw():
            if not chunk:
                continue
            if output.tell() + len(chunk) > maximum:
                raise ByteLimitExceeded("source_streaming_byte_limit")
            output.write(chunk)
            if idle is not None:
                timer.reschedule(asyncio.get_running_loop().time() + idle)


INTERRUPTIONS = (OSError, httpx.TransportError)


@asynccontextmanager
async def remaining(client, response, offset, value, timeout):
    headers = dict(response.request.headers)
    headers.update({"range": f"bytes={offset}-", "if-range": value})
    request = client.build_request("GET", response.url, headers=headers)
    try:
        async with asyncio.timeout(min(timeout, MAX_HEADER_SECONDS)):
            tail = await client.send(request, stream=True)
    except (httpx.HTTPError, TimeoutError, OSError, ValueError) as error:
        raise IncompleteTransfer(f"source_range_request_failed:{type(error).__name__}") from error
    try:
        yield tail
    finally:
        await tail.aclose()


async def receive(client, response, profile, *, legacy, identity):
    length = response.headers.get("content-length")
    total = int(length) if length is not None else None
    if total is not None and total > profile.max_bytes:
        raise ByteLimitExceeded("source_declared_byte_limit")
    output = io.BytesIO()
    if legacy:
        await consume(response, output, profile.max_bytes, None)
        return output.getvalue(), []
    if response.status_code == 206:
        raise IncompleteTransfer("source_unsolicited_partial_response")
    idle = min(profile.timeout_seconds, MAX_IDLE_SECONDS)
    try:
        await consume(response, output, profile.max_bytes, idle)
    except INTERRUPTIONS as error:
        failure = type(error).__name__
    else:
        if total is None or output.tell() == total or response.status_code in (204, 304):
            return output.getvalue(), []
        failure = "length_mismatch"

    offset = output.tell()
    check = validator(response.headers)
    if not (response.status_code == 200 and total and 0 < offset < total and check):
        raise IncompleteTransfer(f"source_body_{failure}:received={offset}:expected={total}")
    await response.aclose()
    name, value = check
    before_external("source_fetch", identity)
    async with remaining(client, response, offset, value, profile.timeout_seconds) as tail:
        if (
            tail.status_code != 206
            or tail.headers.get(name) != value
            or tail.headers.get("content-range") != f"bytes {offset}-{total - 1}/{total}"
            or tail.headers.get("content-encoding") != response.headers.get("content-encoding")
        ):
            raise IncompleteTransfer("source_range_not_verified")
        try:
            await consume(tail, output, total, idle)
        except INTERRUPTIONS as error:
            raise IncompleteTransfer(
                f"source_range_interrupted:received={output.tell()}:expected={total}"
            ) from error
        if output.tell() != total:
            raise IncompleteTransfer("source_range_length_mismatch")
    return output.getvalue(), [f"http_range_resumed_at_byte_{offset}"]
