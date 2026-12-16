"""Confidential OIDC client. One pinned issuer and redirect, code flow and S256 only."""

import base64
import hashlib
import hmac
import re
from urllib.parse import quote_plus, urlencode, urlsplit

import httpx
from pydantic import Field, field_validator

from podgen.domain.canonical import canonical_bytes, load_unique_json
from podgen.domain.errors import ContractError

from ..input_types import Input
from .access import LoginRequired
from .id_token import verify
from .sessions import consume_attempt, new_secret, start_attempt


class Provider(Input):
    public_origin: str
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    client_id: str = Field(min_length=1, max_length=512)

    @field_validator("public_origin", "issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")
    @classmethod
    def https_only(cls, value, info):
        url = urlsplit(value)
        if (
            not value.startswith("https://")
            or not url.hostname
            or url.username is not None
            or url.port == 0
            or not value.isascii()
            or len(value) > 1024
            or re.search(r"[\x00-\x20\x7f\\?#]", value)
            or (
                info.field_name == "public_origin"
                and (url.path or url.netloc != url.netloc.lower() or url.port == 443)
            )
        ):
            raise ValueError("An absolute HTTPS endpoint without embedded credentials or query is required.")
        return value

    @property
    def redirect(self):
        return self.public_origin + "/api/auth/callback"


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _derive(browser, state, label):
    return _b64(hmac.digest(browser.encode("ascii"), f"podgen/{label}/1/{state}".encode("ascii"), "sha256"))


def _json(client, method, url, **kwargs):
    try:
        with client.stream(
            method, url, headers={"Accept": "application/json", "Accept-Encoding": "identity"}, **kwargs
        ) as response:
            if method == "POST" and response.status_code in (400, 401):
                raise LoginRequired()
            if (
                response.status_code != 200
                or response.headers.get("content-encoding", "identity").lower() != "identity"
            ):
                raise ContractError("identity_provider_unavailable")
            raw = bytearray()
            for part in response.iter_bytes():
                if len(raw) + len(part) > 256 * 1024:
                    raise ContractError("identity_provider_unavailable")
                raw.extend(part)
        value = load_unique_json(raw)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except ContractError:
        raise
    except (httpx.HTTPError, ValueError, RecursionError):
        raise ContractError("identity_provider_unavailable") from None


class AuthorizationCode:
    def __init__(self, provider, client_secret, *, transport=None):
        if not client_secret:
            raise ContractError("missing_oidc_client_secret")
        self.provider = provider
        self._secret = client_secret
        self._transport = transport
        self._binding = hashlib.sha256(canonical_bytes(provider.model_dump())).digest()

    def begin(self, database):
        state, browser = new_secret(), new_secret()
        start_attempt(database, state, browser, self._binding)
        verifier = _derive(browser, state, "verifier")
        query = urlencode(
            dict(
                client_id=self.provider.client_id,
                redirect_uri=self.provider.redirect,
                response_type="code",
                scope="openid",
                state=state,
                nonce=_derive(browser, state, "nonce"),
                code_challenge_method="S256",
                code_challenge=_b64(hashlib.sha256(verifier.encode("ascii")).digest()),
            )
        )
        return self.provider.authorization_endpoint + "?" + query, browser

    def finish(self, database, browser, state, code, *, issuer=None):
        consume_attempt(database, state, browser, self._binding)
        if (
            not code
            or len(code) > 4096
            or not code.isascii()
            or (issuer is not None and issuer != self.provider.issuer)
        ):
            raise LoginRequired()
        # No provider cookies, response bodies or bearer tokens survive this exchange.
        with httpx.Client(
            timeout=httpx.Timeout(8, connect=4),
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        ) as client:
            tokens = _json(
                client,
                "POST",
                self.provider.token_endpoint,
                auth=(quote_plus(self.provider.client_id), quote_plus(self._secret)),
                data=dict(
                    grant_type="authorization_code",
                    code=code,
                    redirect_uri=self.provider.redirect,
                    code_verifier=_derive(browser, state, "verifier"),
                ),
            )
            if "error" in tokens or not tokens.get("id_token"):
                raise LoginRequired()
            client.cookies.clear()
            keys = _json(client, "GET", self.provider.jwks_uri)
        return verify(tokens, keys, self.provider, nonce=_derive(browser, state, "nonce"), code=code)
