"""Reject untrusted requests before reading their bodies. Never echo provider or database errors."""

import logging
import re
import secrets
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.text_projections import text_projections

from .context import SESSION_COOKIE
from .identity import sessions
from .identity.access import LoginRequired

log = logging.getLogger(__name__)


class FieldError(BaseModel):
    field: str
    message: str


class Error(BaseModel):
    code: str
    fields: list[FieldError] | None = None


ERRORS = {n: {"model": Error} for n in (400, 401, 403, 404, 405, 409, 413, 422, 429, 500, 503)}
for status in (429, 503):
    ERRORS[status]["headers"] = {
        "Retry-After": {"description": "Time to wait in seconds", "schema": {"type": "integer"}}
    }
_UNAVAILABLE = {
    "worker_unavailable",
    "media_storage_unavailable",
    "spending_control_unavailable",
    "new_spending_paused",
    "background_processor_unavailable",
    "identity_provider_unavailable",
    "workspace_presets_unavailable",
}
_SAFE = {"GET", "HEAD", "OPTIONS"}
_MAX_BODY = 256 * 1024


def failure(code, status):
    return JSONResponse(
        {"code": code}, status_code=status, headers={"Retry-After": "5"} if status in (429, 503) else None
    )


def handlers(app):
    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        response = failure(
            {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "invalid_request"),
            error.status_code,
        )
        if error.headers and "Allow" in error.headers:
            response.headers["Allow"] = error.headers["Allow"]
        return response

    @app.exception_handler(ContractError)
    async def contract_error(request, error):
        status = 422
        if isinstance(error, LoginRequired):
            status = 401
        elif isinstance(error, AccessDenied):
            status = 404
        elif error.code in _UNAVAILABLE:
            status = 503
        elif error.code == "request_rate_limited":
            status = 429
        elif isinstance(error, Conflict):
            status = 409
        code = error.code if re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", error.code) else "invalid_request"
        return failure(code, status)

    @app.exception_handler(PermissionError)
    async def permission_error(request, error):
        return failure("action_forbidden", 403)

    @app.exception_handler(OperationalError)
    @app.exception_handler(DatabaseTimeout)
    async def database_error(request, error):
        if isinstance(error, DatabaseTimeout) and request.app.state.config.hosted:
            request.app.state.metrics.pool_wait.inc()
        log.warning("database_unavailable")
        return failure("database_unavailable", 503)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return JSONResponse(
            {
                "code": "validation_error",
                "fields": [
                    {"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in error.errors()
                ],
            },
            status_code=422,
        )


class BrowserBoundary:
    def __init__(self, app, *, origin=None, local_csrf=None):
        self.app = app
        self.origin = origin
        self.authority = urlsplit(origin).netloc if origin else None
        self.local_csrf = local_csrf

    def reject(self, scope):
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        if len(hosts) != 1:
            return failure("invalid_host", 403)
        if self.origin:
            if hosts[0] != self.authority or scope["scheme"] != "https":
                return failure("invalid_origin", 403)
        elif not re.fullmatch(r"(127\.0\.0\.1|localhost|testserver)(:\d{1,5})?", hosts[0]):
            return failure("local_host_required", 403)
        if scope["method"] in _SAFE:
            return None
        origins = headers.getlist("origin")
        if self.origin:
            if origins != [self.origin]:
                return failure("same_origin_action_required", 403)
            try:
                csrf = sessions.csrf_token(Request(scope).cookies.get(SESSION_COOKIE))
            except LoginRequired:
                return failure("login_required", 401)
        else:
            if origins and origins != [scope["scheme"] + "://" + hosts[0]]:
                return failure("same_origin_action_required", 403)
            csrf = self.local_csrf
        supplied = headers.getlist("x-podgen-csrf")
        if len(supplied) != 1 or not supplied[0].isascii() or not secrets.compare_digest(supplied[0], csrf):
            return failure("same_origin_action_required", 403)
        if self.origin:
            sizes = headers.getlist("content-length")
            if (
                len(sizes) > 1
                or sizes
                and ("transfer-encoding" in headers or not re.fullmatch(r"[0-9]{1,9}", sizes[0]))
            ):
                return failure("invalid_content_length", 400)
            if sizes and int(sizes[0]) > _MAX_BODY:
                return failure("request_body_too_large", 413)
            if len(headers.getlist("x-podgen-quote")) > 1:
                return failure("ambiguous_quote", 400)
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        started = False

        async def protected(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer" if self.origin else "same-origin"
                headers["Content-Security-Policy"] = (
                    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; media-src 'self'; connect-src 'self'; "
                    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
                )
                if self.origin or scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        error = self.reject(scope)
        if error is not None:
            return await error(scope, receive, protected)
        # Fixed-size messages are bounded by the HTTP parser and the check above.
        # HTTP/2 requests and streamed JSON may arrive without a declared length.
        if self.origin and scope["method"] not in _SAFE and "content-length" not in Headers(scope=scope):
            body = bytearray()
            try:
                async for chunk in Request(scope, receive).stream():
                    if len(body) + len(chunk) > _MAX_BODY:
                        return await failure("request_body_too_large", 413)(scope, receive, protected)
                    body.extend(chunk)
            except ClientDisconnect:
                return
            original = receive
            delivered = False

            async def replay():
                nonlocal delivered
                if delivered:
                    return await original()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            receive = replay
        try:
            with text_projections():
                return await self.app(scope, receive, protected)
        except Exception as exc:
            if not self.origin:
                raise
            log.error("request_failed error=%s", type(exc).__name__)
            if started:
                # Do not append JSON to a partial WAV, or expose a transport traceback.
                raise RuntimeError("response_interrupted") from None
            return await failure("internal_error", 500)(scope, receive, protected)
