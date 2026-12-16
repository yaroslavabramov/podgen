"""Request-local principals on process-owned database and object clients."""

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Callable
from uuid import UUID

from fastapi import Depends, Request

from podgen.persistence.repository import Repository

from .auditions.store import Auditions
from .casting.voices import VoiceLibrary
from .config import WebConfig, WorkspaceSettings
from .identity import access, sessions
from .store import WebStore

SESSION_COOKIE = "__Host-podgen"
LOGIN_COOKIE = "__Host-podgen-login"


@dataclass(frozen=True)
class WebContext:
    store: WebStore
    config: WebConfig | WorkspaceSettings
    voices: VoiceLibrary
    auditions: Auditions
    available: Callable


def workspace_path(request: Request, project_id: UUID):
    request.state.project_id = project_id


def _resolve(request, tx, *, presets):
    state = request.app.state
    if not state.config.hosted:
        return state.local
    token = sessions.fingerprint(request.cookies.get(SESSION_COOKIE))
    grant, body = access.resolve(
        tx, token, request.state.project_id, bundle_hash=state.config.bundle_hash if presets else None
    )
    state.traffic.check_account(grant.account_id, request.method)
    settings = state.config.bind(body, presets=presets)
    repo = Repository(state.database, state.objects, grant.actor_id, purpose="evaluation")
    store = WebStore(repo, grant.project_id, grant=grant, funding=state.funding)
    voices = VoiceLibrary(authorize=store.check_access, hosted=True, store=store)
    return WebContext(store, settings, voices, Auditions(store, offers=settings), state.available)


@contextmanager
def workspace_read(request: Request, *, presets=False, spend=False):
    """Authorize and read from a single snapshot. Never carry it over external I/O."""
    with request.app.state.database.read_transaction() as tx:
        ctx = _resolve(request, tx, presets=presets)
        if ctx.store.hosted:
            ctx.store.grant.require(spend=spend)
        else:
            ctx.store.authorize(tx, spend=spend)
        yield ctx, tx


def _context(request, *, presets):
    if not request.app.state.config.hosted:
        return request.app.state.local
    with request.app.state.database.read_transaction() as tx:
        return _resolve(request, tx, presets=presets)


def workspace(request: Request):
    return _context(request, presets=False)


def configured_workspace(request: Request):
    return _context(request, presets=True)


Scope = Annotated[WebContext, Depends(workspace)]
Configured = Annotated[WebContext, Depends(configured_workspace)]
