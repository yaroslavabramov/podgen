"""Confidential OIDC client. One pinned issuer and redirect, code flow and S256 only."""

import base64
import hashlib
import hmac
import re
from urllib.parse import quote_plus, urlsplit

import httpx
from authlib.oauth2 import OAuth2Error
from authlib.oauth2.client import OAuth2Client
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


class _ProviderTransport(httpx.BaseTransport):
    """Limit untrusted identity responses before either JSON decoder sees them."""

    def __init__(self, transport):
        self.transport = transport or httpx.HTTPTransport(retries=0, trust_env=False)

    def close(self):
        self.transport.close()

    def handle_request(self, request):
        response = self.transport.handle_request(request)
        try:
            if request.method == "POST" and response.status_code in (400, 401):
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
            if not isinstance(load_unique_json(raw), dict):
                raise ContractError("identity_provider_unavailable")
            return httpx.Response(200, content=bytes(raw), headers={"content-type": "application/json"})
        finally:
            response.close()


class AuthorizationCode:
    def __init__(self, provider, client_secret, *, transport=None):
        if not client_secret:
            raise ContractError("missing_oidc_client_secret")
        self.provider = provider
        self._secret = client_secret
        self._transport = transport
        self._binding = hashlib.sha256(canonical_bytes(provider.model_dump())).digest()

    def _client(self, session=None):
        return OAuth2Client(
            session,
            client_id=self.provider.client_id,
            scope="openid",
            redirect_uri=self.provider.redirect,
            code_challenge_method="S256",
        )

    def begin(self, database):
        state, browser = new_secret(), new_secret()
        url, _ = self._client().create_authorization_url(
            self.provider.authorization_endpoint,
            state=state,
            nonce=_derive(browser, state, "nonce"),
            code_verifier=_derive(browser, state, "verifier"),
        )
        start_attempt(database, state, browser, self._binding)
        return url, browser

    def finish(self, database, browser, state, code, *, issuer=None):
        consume_attempt(database, state, browser, self._binding)
        if (
            not code
            or len(code) > 4096
            or not code.isascii()
            or (issuer is not None and issuer != self.provider.issuer)
        ):
            raise LoginRequired()
        try:
            with httpx.Client(
                timeout=httpx.Timeout(8, connect=4),
                follow_redirects=False,
                trust_env=False,
                transport=_ProviderTransport(self._transport),
                headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            ) as client:
                tokens = self._client(client).fetch_token(
                    self.provider.token_endpoint,
                    grant_type="authorization_code",
                    code=code,
                    code_verifier=_derive(browser, state, "verifier"),
                    auth=(quote_plus(self.provider.client_id), quote_plus(self._secret)),
                )
                if not tokens.get("id_token"):
                    raise LoginRequired()
                keys = client.get(self.provider.jwks_uri).json()
        except ContractError:
            raise
        except OAuth2Error:
            raise LoginRequired() from None
        except (httpx.HTTPError, ValueError, TypeError, OverflowError, RecursionError):
            raise ContractError("identity_provider_unavailable") from None
        return verify(tokens, keys, self.provider, nonce=_derive(browser, state, "nonce"), code=code)
