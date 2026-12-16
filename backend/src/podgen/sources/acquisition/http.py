"""Streaming bounded HTTP acquisition; extraction never performs another fetch."""

import asyncio
from urllib.parse import urljoin, urlparse

import httpx

from podgen.domain.acquisition import FetchedDocument
from podgen.domain.dispatch import before_external, is_hosted
from podgen.persistence.repository import timestamp

from .network import GuardedTransport, _check_ssrf
from .transfer import MAX_HEADER_SECONDS, MAX_TRANSFER_SECONDS, receive


def origin(url):
    p = urlparse(url)
    return p.scheme.lower(), p.hostname, p.port or (443 if p.scheme == "https" else 80)


class HttpSourceFetcher:
    def __init__(self, *, transport=None, legacy=False, identity="http-range"):
        self.legacy, self.identity = legacy, identity
        self.transport = transport

    async def fetch(self, url, profile, *, headers=None):
        request_headers = {
            "User-Agent": profile.user_agent,
            "Accept-Language": profile.accept_language,
            "Accept-Encoding": "identity",
            "Accept": "text/html,application/pdf,*/*;q=0.8",
        }
        request_headers.update(headers or {})
        initial = profile.timeout_seconds if self.legacy else min(profile.timeout_seconds, MAX_HEADER_SECONDS)
        async with asyncio.timeout(initial) as deadline:
            async with httpx.AsyncClient(
                timeout=profile.timeout_seconds,
                follow_redirects=False,
                trust_env=False,
                transport=self.transport or GuardedTransport(),
            ) as client:
                current, redirects = url, []
                for hop in range(profile.max_redirects + 1):
                    if is_hosted():
                        # The initial request is authorized by acquire_document. A redirect
                        # starts a new network action, even when it stays on the same host.
                        if hop:
                            before_external("source_fetch", self.identity)
                        await asyncio.to_thread(_check_ssrf, current)
                    else:
                        _check_ssrf(current)
                    async with client.stream("GET", current, headers=request_headers) as response:
                        response_headers = {
                            k.lower(): v for k, v in response.headers.items() if k.lower() != "set-cookie"
                        }
                        if response.status_code in (301, 302, 303, 307, 308):
                            if hop == profile.max_redirects:
                                raise ValueError("source_redirect_limit")
                            location = response.headers.get("location")
                            if not location:
                                raise ValueError("source_redirect_without_location")
                            target = urljoin(str(response.url), location)
                            if not is_hosted():
                                _check_ssrf(target)
                            redirects.append(
                                dict(
                                    url=str(response.url),
                                    status=response.status_code,
                                    location=location,
                                    resolved_target=target,
                                    headers=response_headers,
                                )
                            )
                            if origin(current) != origin(target):
                                request_headers = {
                                    k: v
                                    for k, v in request_headers.items()
                                    if k.lower() not in ("authorization", "cookie", "proxy-authorization")
                                }
                                client.cookies.clear()
                            current = target
                            continue
                        if not self.legacy:
                            deadline.reschedule(asyncio.get_running_loop().time() + MAX_TRANSFER_SECONDS)
                        body, limitations = await receive(
                            client, response, profile, legacy=self.legacy, identity=self.identity
                        )
                        return FetchedDocument(
                            url,
                            str(response.url),
                            redirects,
                            response.status_code,
                            response_headers,
                            body,
                            timestamp(),
                            limitations=limitations,
                        )
                raise ValueError("source_redirect_limit")
