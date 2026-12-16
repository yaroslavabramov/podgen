"""Single raw HTTP exchange shared by audio provider ports; no retry policy."""

import time
from contextlib import nullcontext
from dataclasses import dataclass
from tempfile import SpooledTemporaryFile

import httpx


@dataclass(frozen=True)
class HttpReceipt:
    status_code: int
    headers: dict[str, str]
    body: bytes
    elapsed_ms: int
    complete: bool = True
    error: str | None = None


# Limit decoded bytes. Return a complete body only after the final chunk.
MAX_RESPONSE_BYTES = 128 * 1024 * 1024


def exchange(client, timeout, method, url, *, content, headers, params=None, limit=MAX_RESPONSE_BYTES):
    """One HTTP exchange. An incomplete body is evidence, never a reason to resend."""
    started = time.monotonic()
    status, response_headers, failure = 0, {}, None
    session = (
        nullcontext(client)
        if client is not None
        else httpx.Client(timeout=timeout, follow_redirects=False, transport=httpx.HTTPTransport(retries=0))
    )
    with SpooledTemporaryFile(max_size=1024 * 1024) as body:
        try:
            with (
                session as http,
                http.stream(
                    method, url, params=params, headers=headers, content=content, follow_redirects=False
                ) as response,
            ):
                status = response.status_code
                response_headers = {
                    k.lower(): v for k, v in response.headers.items() if k.lower() != "set-cookie"
                }
                for chunk in response.iter_bytes():
                    remaining = limit - body.tell()
                    if len(chunk) > remaining:
                        body.write(chunk[:remaining])
                        failure = "ResponseTooLarge"
                        break
                    body.write(chunk)
        except (httpx.HTTPError, OSError) as error:
            failure = type(error).__name__
        body.seek(0)
        return HttpReceipt(
            status,
            response_headers,
            body.read(),
            round((time.monotonic() - started) * 1000),
            failure is None,
            failure,
        )


class RawAudioTransport:
    def __init__(
        self, *, timeout_seconds=900, client=None, auth_header="authorization", auth_prefix="Bearer "
    ):
        self.timeout_seconds, self.client = timeout_seconds, client
        self.auth_header, self.auth_prefix = auth_header, auth_prefix

    def submit(self, request, wire_body, credential):
        headers = dict(request["headers"], **{self.auth_header: self.auth_prefix + credential})
        return exchange(
            self.client,
            httpx.Timeout(self.timeout_seconds, connect=10),
            "POST",
            request["url"],
            headers=headers,
            content=wire_body,
        )
