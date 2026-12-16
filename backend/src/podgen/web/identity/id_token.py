"""A signed identity is the pair (issuer, subject). No profile claim confers permissions."""

import base64
import hashlib
import hmac
import re

import jwt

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
    key = jwt.algorithms.RSAAlgorithm.from_jwk(data)
    if key.key_size < 2048 or key.key_size > 8192:
        raise LoginRequired()
    return key


def _check_hash(value, expected):
    if not isinstance(value, str) or not isinstance(expected, str) or not value:
        raise LoginRequired()
    digest = hashlib.sha256(value.encode("ascii")).digest()
    if not hmac.compare_digest(base64.urlsafe_b64encode(digest[:16]).rstrip(b"="), expected.encode("ascii")):
        raise LoginRequired()


def verify(tokens, jwks, provider, *, nonce, code):
    try:
        token = tokens["id_token"]
        if not isinstance(token, str) or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
            raise LoginRequired()
        header, payload, _ = token.split(".")
        header = load_unique_json(jwt.utils.base64url_decode(header))
        if not isinstance(header, dict) or not isinstance(
            load_unique_json(jwt.utils.base64url_decode(payload)), dict
        ):
            raise LoginRequired()
        claims = jwt.decode(
            token,
            _signing_key(header, jwks),
            algorithms=["RS256"],
            issuer=provider.issuer,
            audience=provider.client_id,
            options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]},
        )
        subject = claims["sub"]
        if (
            claims["aud"] not in (provider.client_id, [provider.client_id])
            or claims.get("azp", provider.client_id) != provider.client_id
            or any(type(claims[k]) is not int for k in ("iat", "exp", "nbf") if k in claims)
            or claims["exp"] <= claims["iat"]
            or not isinstance(claims["nonce"], str)
            or not hmac.compare_digest(claims["nonce"], nonce)
            or not isinstance(subject, str)
            or not re.fullmatch(r"[ -~]{1,255}", subject)
        ):
            raise LoginRequired()
        if "at_hash" in claims:
            _check_hash(tokens.get("access_token"), claims["at_hash"])
        if "c_hash" in claims:
            _check_hash(code, claims["c_hash"])
        return Identity(provider.issuer, subject)
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise LoginRequired() from None
