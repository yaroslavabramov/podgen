"""Same-origin HTTP boundary for the local Podgen installation."""

import secrets
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import Database, one
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository

from .contracts import DEFERRED, ShowCreate, ShowUpdate
from .episode_routes import routes as episode_routes
from .store import WebStore
from .worker import Worker


def create_app(config, *, repository=None, start_worker=True, voice_library=None, audition_executor=None):
    repo = repository or Repository(
        Database(config.database_url), FileObjectStore(config.objects), config.actor, purpose="evaluation"
    )
    store = WebStore(repo, config.project)
    csrf = secrets.token_urlsafe(32)
    from functools import partial

    from podgen.web.casting_routes import routes as casting_routes
    from podgen.web.casting_routes import validate_show

    from .auditions.execution import execute as audition_execute
    from .auditions.store import Auditions
    from .casting.voices import VoiceLibrary

    def authorize_voices():
        with repo.database.read_transaction() as tx:
            store.authorize(tx)

    voices = voice_library or VoiceLibrary(authorize=authorize_voices)
    auditions = Auditions(
        store, audition_executor or partial(audition_execute, paid=config.enable_paid_previews)
    )
    worker = Worker(store, paid=config.enable_paid_actions, auditions=auditions)

    @asynccontextmanager
    async def lifespan(app):
        with repo.database.read_transaction() as tx:
            store.authorize(tx)
            one(tx, "SELECT 1 FROM web_shows LIMIT 1")
        if start_worker:
            worker.start()
        try:
            yield
        finally:
            if start_worker:
                worker.close()
            if repository is None and not worker.thread.is_alive():
                repo.database.engine.dispose()

    app = FastAPI(title="Podgen local interface", version="1", lifespan=lifespan)
    app.state.store, app.state.worker = store, worker
    app.state.auditions = auditions

    def available():
        return not start_worker or worker.thread.is_alive()

    app.include_router(casting_routes(store, config, voices, auditions, available=available))

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        # Host validation also rejects DNS rebinding to the loopback server.
        host = request.url.hostname
        if host not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"code": "local_host_required"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            expected = f"{request.url.scheme}://{request.headers.get('host')}"
            if (origin is not None and origin != expected) or not secrets.compare_digest(
                request.headers.get("x-podgen-csrf", ""), csrf
            ):
                return JSONResponse({"code": "same_origin_action_required"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; media-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ContractError)
    async def contract_error(request, error):
        status = 404 if isinstance(error, AccessDenied) else 409 if isinstance(error, Conflict) else 422
        return JSONResponse({"code": error.code}, status_code=status)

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

    @app.get("/api/session")
    def session():
        with repo.database.read_transaction() as tx:
            store.authorize(tx)
        return dict(
            csrf_token=csrf,
            actor_id=str(repo.actor_id),
            project_id=str(config.project),
            paid_actions=config.enable_paid_actions,
            paid_previews=config.enable_paid_previews,
            presets=[p.public() for p in config.presets.values()],
            deferred=DEFERRED,
        )

    @app.get("/api/shows")
    def shows():
        return store.shows()

    @app.post("/api/shows", status_code=201)
    def add_show(body: ShowCreate):
        with repo.database.read_transaction() as tx:
            store.authorize(tx, write=True)
        body = validate_show(config, voices, body)
        return store.save_show(body.model_dump(mode="json", exclude={"show_id"}), body.show_id)

    @app.put("/api/shows/{identity}")
    def update_show(identity: UUID, body: ShowUpdate):
        with repo.database.read_transaction() as tx:
            store.authorize(tx, write=True)
        body = validate_show(config, voices, body)
        return store.save_show(
            body.model_dump(mode="json", exclude={"expected_revision"}), identity, body.expected_revision
        )

    app.include_router(episode_routes(store, config, available=available))

    if config.frontend.is_dir():
        app.mount("/", StaticFiles(directory=config.frontend, html=True), name="frontend")
    return app
