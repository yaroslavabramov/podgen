from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx
import pytest
from pydantic import ValidationError

from podgen.domain.errors import ContractError
from podgen.persistence.database import query
from podgen.web.identity import sessions
from podgen.web.identity.access import LoginRequired
from podgen.web.identity.oidc import AuthorizationCode, Provider

from .oidc_support import Issuer


def test_one_time_callback_bound_to_browser_and_provider(database):
    server = Issuer()
    location, browser = server.client.begin(database)
    state, code = server.code(location, "subject")
    assert urlsplit(location).netloc == "login.example"
    assert browser not in location
    with pytest.raises(LoginRequired):
        server.client.finish(database, sessions.new_secret(), state, code)
    different = AuthorizationCode(server.settings.model_copy(update={"client_id": "new-client"}), "test")
    with pytest.raises(LoginRequired):
        different.finish(database, browser, state, code)
    assert not server.calls

    def exchange(_):
        try:
            return server.client.finish(database, browser, state, code)
        except LoginRequired:
            return None

    with ThreadPoolExecutor(4) as threads:
        results = list(threads.map(exchange, range(4)))
    assert results.count(None) == 3
    assert sessions.Identity(server.settings.issuer, "subject") in results
    assert server.calls == ["/token", "/jwks"]


def test_reject_foreign_expired_or_malformed_identity(database):
    server = Issuer()
    for changes in (
        {"iss": "https://other.example"},
        {"aud": "other"},
        {"aud": ["podgen", "other"]},
        {"azp": "other"},
        {"nonce": "incorrect"},
        {"iat": 2**33},
        {"exp": 0},
        {"at_hash": "wrong"},
        {"sub": ""},
        {"sub": 123},
        {"sub": "a" * 256},
        {"c_hash": "wrong"},
        {"nbf": 2**33},
    ):
        location, browser = server.client.begin(database)
        state, code = server.code(location, "subject", **changes)
        with pytest.raises(LoginRequired):
            server.client.finish(database, browser, state, code)
    for keys in ([], Issuer().keys, server.keys * 2, [dict(server.keys[0], use="enc")]):
        server.keys = keys
        location, browser = server.client.begin(database)
        state, code = server.code(location, "subject")
        with pytest.raises(LoginRequired):
            server.client.finish(database, browser, state, code)


def test_provider_failure_never_replays_code_or_follows_redirect(database):
    def redirect(req):
        assert req.url.host == "login.example"
        return httpx.Response(307, headers={"location": "https://other.example/"})

    server = Issuer()
    client = AuthorizationCode(server.settings, "test", transport=httpx.MockTransport(redirect))
    location, browser = client.begin(database)
    state, code = server.code(location, "hello")
    with pytest.raises(ContractError, match="identity_provider_unavailable"):
        client.finish(database, browser, state, code)
    with pytest.raises(LoginRequired):
        server.client.finish(database, browser, state, code)
    location, browser = client.begin(database)
    state, code = server.code(location, "hello")
    with database.transaction() as tx:
        query(
            tx,
            "UPDATE web_login_attempts SET expires_at=now() WHERE state_hash=:s",
            s=sessions.fingerprint(state),
        )
    with pytest.raises(LoginRequired):
        server.client.finish(database, browser, state, code)
    assert not server.calls


def test_identity_endpoints_are_static_https():
    settings = Issuer().settings.model_dump()
    for endpoint in ("http://invalid", "https://name@host/keys", "https://a#b", "https://t\\@other/"):
        with pytest.raises(ValidationError):
            Provider(**dict(settings, jwks_uri=endpoint))
    with pytest.raises(ValidationError):
        Provider(**dict(settings, public_origin="https://site.example/not-an-origin"))
