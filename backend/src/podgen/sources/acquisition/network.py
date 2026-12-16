"""Validate source destinations and connect only to the addresses just checked."""

import asyncio
import ipaddress
import socket
import time
from contextlib import contextmanager
from urllib.parse import urlparse

import httpcore
import httpx

from podgen.domain.dispatch import is_hosted

_DEFAULT_PORTS = {"http": 80, "https": 443}


class DNSResolutionError(ValueError):
    pass


def _resolve_host_infos(hostname, *, retries=2, retry_delay_seconds=0.05):
    if is_hosted() and not hostname.endswith("."):
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            # Do not expand an untrusted name through the worker's DNS search domains.
            hostname += "."
    for attempt in range(retries):
        try:
            return socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        except socket.gaierror as error:
            if attempt + 1 == retries:
                raise DNSResolutionError(f"DNS resolution failed for {hostname}: {error}") from error
            time.sleep(retry_delay_seconds)


def _validated_public_ip_strings(hostname):
    addresses = []
    hosted = is_hosted()
    for _, _, _, _, sockaddr in _resolve_host_infos(hostname):
        ip = ipaddress.ip_address(sockaddr[0])
        if not ip.is_global or (
            hosted
            and (
                ip.is_multicast
                or ip.is_reserved
                or (ip.version == 6 and (ip.is_site_local or ip.scope_id is not None))
            )
        ):
            if hosted:
                # A failed tool request can include diagnostics in the writing context.
                raise ValueError("SSRF blocked: source_address_not_public")
            raise ValueError(f"SSRF blocked: {hostname} resolves to non-public address {ip}")
        if str(ip) not in addresses:
            addresses.append(str(ip))
    if not addresses:
        raise DNSResolutionError(f"DNS returned no addresses for {hostname}")
    return addresses


def validate_destination(url):
    """Parse without network I/O. The fetcher checks DNS under the dispatch guard."""
    parsed = urlparse(url)
    if parsed.scheme not in _DEFAULT_PORTS or not parsed.hostname:
        raise ValueError("source_url_requires_public_http_or_https")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("source_url_credentials_forbidden")
    if parsed.port is not None and not 0 < parsed.port <= 65535:
        raise ValueError("source_url_invalid_port")
    if is_hosted():
        if parsed.port is not None and parsed.port != _DEFAULT_PORTS[parsed.scheme]:
            raise ValueError("source_url_requires_standard_port")
        host = parsed.hostname.rstrip(".")
        if "%" in host or "\\" in parsed.netloc or ("." not in host and ":" not in host):
            raise ValueError("source_url_requires_public_host")
    return parsed.hostname


def _check_ssrf(url):
    _validated_public_ip_strings(validate_destination(url))


class _SSRFGuardedNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, backend=None):
        self._backend = backend or httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if is_hosted() and port not in _DEFAULT_PORTS.values():
            raise httpcore.ConnectError("source_url_requires_standard_port")
        last_error = None
        addresses = await asyncio.to_thread(_validated_public_ip_strings, str(host))
        for address in addresses:
            try:
                return await self._backend.connect_tcp(
                    address, port, timeout=timeout, local_address=local_address, socket_options=socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                last_error = error
        raise last_error or httpcore.ConnectError("No validated public address")

    async def connect_unix_socket(self, *args, **kwargs):
        raise httpcore.ConnectError("Unix sockets are disabled for source acquisition")

    async def sleep(self, seconds):
        await self._backend.sleep(seconds)


@contextmanager
def _transport_errors():
    try:
        yield
    except httpcore.TimeoutException as error:
        raise httpx.TimeoutException(str(error)) from error
    except (httpcore.NetworkError, httpcore.ProtocolError, httpcore.UnsupportedProtocol) as error:
        raise httpx.TransportError(str(error)) from error


class _Stream(httpx.AsyncByteStream):
    def __init__(self, response):
        self.response = response

    async def __aiter__(self):
        with _transport_errors():
            async for chunk in self.response.aiter_stream():
                yield chunk

    async def aclose(self):
        with _transport_errors():
            await self.response.aclose()


class GuardedTransport(httpx.AsyncBaseTransport):
    """Keep the URL and TLS hostname intact. Only the dialler gets the validated IP."""

    def __init__(self):
        self.pool = httpcore.AsyncConnectionPool(network_backend=_SSRFGuardedNetworkBackend(), retries=0)

    async def aclose(self):
        await self.pool.aclose()

    async def handle_async_request(self, request):
        outgoing = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        with _transport_errors():
            response = await self.pool.handle_async_request(outgoing)
        return httpx.Response(
            response.status,
            headers=response.headers,
            stream=_Stream(response),
            extensions=response.extensions,
        )
