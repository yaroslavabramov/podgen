"""Exercise the public HTTPX/httpcore boundary over a deterministic in-memory socket."""

import httpcore
import httpx
import pytest

from podgen.sources.acquisition import network


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [False, True])
async def test_transport_preserves_host_tls_and_streaming_errors(monkeypatch, timeout):
    connected, sent, sni, closed = [], [], [], []

    class Socket(httpcore.AsyncNetworkStream):
        async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            sni.append(server_hostname)
            return self

        async def write(self, buffer, timeout=None):
            sent.append(buffer)

        async def read(self, max_bytes, timeout=None):
            return b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc"

        async def aclose(self):
            closed.append(True)

    async def dial(self, host, port, **kwargs):
        connected.append((host, port))
        if timeout:
            raise httpcore.ConnectTimeout("test")
        return Socket()

    monkeypatch.setattr(network, "_validated_public_ip_strings", lambda host: ["203.0.113.14"])
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", dial)
    async with httpx.AsyncClient(transport=network.GuardedTransport()) as client:
        url = "https://source.example/article?field=1"
        if timeout:
            with pytest.raises(httpx.TimeoutException):
                await client.get(url)
        else:
            async with client.stream("GET", url) as response:
                assert await response.aread() == b"abc"
            assert b"GET /article?field=1 HTTP/1.1\r\nHost: source.example" in b"".join(sent)
            assert sni == ["source.example"]
    assert connected == [("203.0.113.14", 443)]
    assert closed == ([] if timeout else [True])
