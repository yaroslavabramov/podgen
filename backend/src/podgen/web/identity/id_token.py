"""A signed identity is the pair (issuer, subject). No profile claim confers permissions."""

import base64
import hmac
import re

from authlib.oidc.core import CodeIDToken
from authlib.oidc.core.util import create_half_hash
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import RSAKey

from podgen.domain.canonical import load_unique_json

from .access import LoginRequired
from .sessions import Identity


def _signing_key(header, jwks):
    kid = header.get("kid")
    if (
        not isinstance(kid, str)
        or not kid
        or header.get("alg") != "RS256"
        or header.keys() & {"crit", "jku", "jwk", "x5u", "b64"}
    ):
        raise LoginRequired()
    keys = jwks.get("keys")
    if not isinstance(keys, list):
        raise LoginRequired()
    matching = [key for key in keys if isinstance(key, dict) and key.get("kid") == kid]
    if len(matching) != 1:
        raise LoginRequired()
    data = matching[0]
    if (
        data.get("kty") != "RSA"
        or data.get("use", "sig") != "sig"
        or data.get("alg", "RS256") != "RS256"
        or data.get("key_ops", ["verify"]) != ["verify"]
        or "d" in data
    ):
        raise LoginRequired()
    key = RSAKey.import_key(data)
    if key.is_private or not 2048 <= key.public_key.key_size <= 8192:
        raise LoginRequired()
    return key


def _segment(value):
    return load_unique_json(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))


def verify(tokens, jwks, provider, *, nonce, code):
    try:
        token = tokens["id_token"]
        if not isinstance(token, str) or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
            raise LoginRequired()
        header, payload, _ = token.split(".")
        header = _segment(header)
        if not isinstance(header, dict) or not isinstance(_segment(payload), dict):
            raise LoginRequired()
        decoded = jwt.decode(token, _signing_key(header, jwks), algorithms=["RS256"])
        claims = CodeIDToken(
            decoded.claims,
            decoded.header,
            options={"iss": {"value": provider.issuer}, "aud": {"value": provider.client_id}},
            params={
                "client_id": provider.client_id,
                "nonce": nonce,
                "access_token": tokens.get("access_token"),
            },
        )
        if "at_hash" in claims and (not claims["at_hash"] or not tokens.get("access_token")):
            raise LoginRequired()
        claims.validate()
        subject = claims["sub"]
        if (
            claims["aud"] not in (provider.client_id, [provider.client_id])
            or claims.get("azp", provider.client_id) != provider.client_id
            or any(type(claims[k]) is not int for k in ("iat", "exp", "nbf") if k in claims)
            or claims["exp"] <= claims["iat"]
            or not isinstance(subject, str)
            or not re.fullmatch(r"[ -~]{1,255}", subject)
        ):
            raise LoginRequired()
        if "c_hash" in claims and not hmac.compare_digest(
            create_half_hash(code, "RS256"), claims["c_hash"].encode("ascii")
        ):
            raise LoginRequired()
        return Identity(provider.issuer, subject)
    except (JoseError, AttributeError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise LoginRequired() from None
