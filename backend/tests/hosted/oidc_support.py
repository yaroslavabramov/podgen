"""Offline OIDC server using real signatures, PKCE verification and one-time codes."""

import hashlib
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from podgen.web.identity.oidc import AuthorizationCode, Provider


class Issuer:
    def __init__(self):
        self.settings = Provider(
            public_origin="https://podgen.example",
            issuer="https://login.example",
            authorization_endpoint="https://login.example/authorize",
            token_endpoint="https://login.example/token",
            jwks_uri="https://keys.example/jwks",
            client_id="podgen",
        )
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        self.keys = [dict(public, kid="key1", alg="RS256", use="sig")]
        self.codes = {}
        self.calls = []
        self.client = AuthorizationCode(self.settings, "test", transport=httpx.MockTransport(self.exchange))

    def code(self, location, subject, **overrides):
        params = parse_qs(urlsplit(location).query, strict_parsing=True)
        assert params["scope"] == ["openid"] and params["code_challenge_method"] == ["S256"]
        assert params["response_type"] == ["code"] and params["redirect_uri"] == [self.settings.redirect]
        code = str(uuid4())
        self.codes[code] = (subject, params, overrides)
        return params["state"][0], code

    def exchange(self, request):
        self.calls.append(request.url.path)
        if request.url.path == "/jwks":
            assert request.method == "GET"
            assert "authorization" not in request.headers and "cookie" not in request.headers
            return httpx.Response(200, json={"keys": self.keys})
        assert request.url.path == "/token" and request.method == "POST"
        assert request.headers["authorization"] == "Basic cG9kZ2VuOnRlc3Q="
        form = parse_qs(request.content.decode(), strict_parsing=True)
        assert form["grant_type"] == ["authorization_code"]
        assert form["redirect_uri"] == [self.settings.redirect]
        code = form["code"][0]
        if code not in self.codes:
            return httpx.Response(400, json={"error": "invalid_grant"})
        subject, params, overrides = self.codes.pop(code)
        challenge = jwt.utils.base64url_encode(hashlib.sha256(form["code_verifier"][0].encode()).digest())
        assert challenge.decode() == params["code_challenge"][0]
        now = int(time.time())
        claims = dict(
            iss=self.settings.issuer,
            aud=self.settings.client_id,
            sub=subject,
            nonce=params["nonce"][0],
            iat=now,
            exp=now + 120,
            roles=["owner", "evaluator"],
            email="shared@example.com",
        )
        claims.update(overrides)
        token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "key1"})
        return httpx.Response(
            200,
            json=dict(id_token=token, access_token="secret", token_type="Bearer"),
            headers={"set-cookie": "test=provider; Path=/"},
        )
