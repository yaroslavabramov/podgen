"""API process. Only a separate worker can claim and execute durable commands."""

import secrets
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from podgen.persistence.database import Database, one
from podgen.persistence.media_integrity import CONCURRENT_MEDIA_DERIVATIONS
from podgen.persistence.repository import Repository

from . import auth_routes, casting_routes, episode_routes, views
from .auditions.store import Auditions
from .casting.voices import VoiceLibrary
from .context import Configured, Scope, WebContext, workspace_path
from .contracts import DEFERRED, ShowCreate, ShowUpdate
from .funding import Funding
from .http_security import ERRORS, BrowserBoundary, handlers
from .identity.oidc import AuthorizationCode
from .jobs.notifications import available as worker_available
from .schema import describe_browser
from .service.metrics import HTTPMetrics
from .service.requests import RequestGate
from .service.traffic import Traffic
from .storage import open_store
from .store import WebStore


class HostedShowCreate(ShowCreate):
    show_id: UUID


def _shows(hosted):
    router = APIRouter(tags=["Shows"])
    create_contract = HostedShowCreate if hosted else ShowCreate

    @router.get("/shows", response_model=list[views.Show])
    def shows(ctx: Scope):
        return ctx.store.shows()

    @router.post("/shows", status_code=201, response_model=views.Show)
    def add_show(ctx: Configured, body: create_contract):
        ctx.store.check_access(write=True)
        body = casting_routes.validate_show(ctx.config, ctx.voices, body)
        return ctx.store.save_show(body.model_dump(mode="json", exclude={"show_id"}), body.show_id)

    @router.put("/shows/{identity}", response_model=views.Show)
    def update_show(ctx: Configured, identity: UUID, body: ShowUpdate):
        ctx.store.check_access(write=True)
        body = casting_routes.validate_show(ctx.config, ctx.voices, body)
        return ctx.store.save_show(
            body.model_dump(mode="json", exclude={"expected_revision"}), identity, body.expected_revision
        )

    return router


def _local(app, repo, config, voices, csrf):
    store = WebStore(repo, config.project, funding=app.state.funding)
    voices = voices or VoiceLibrary(authorize=store.check_access, store=store)
    auditions = Auditions(store)
    app.state.store, app.state.auditions = store, auditions
    app.state.local = WebContext(store, config, voices, auditions, app.state.available)
    app.add_middleware(BrowserBoundary, local_csrf=csrf)
    router = APIRouter(prefix="/api")

    @router.get("/session", response_model=views.LocalSession)
    def session():
        store.check_access()
        return dict(
            csrf_token=csrf,
            actor_id=repo.actor_id,
            project_id=config.project,
            paid_actions=config.enable_paid_actions,
            paid_previews=config.enable_paid_previews,
            presets=[p.public() for p in config.presets.values()],
            deferred=DEFERRED,
        )

    return router


def create_app(config, *, repository=None, voice_library=None, available=None, identity_transport=None):
    if config.hosted and (repository is not None or voice_library is not None):
        raise ValueError("hosted_api_has_no_installation_actor")
    if repository:
        database = repository.database
    elif config.hosted:
        # A cold waveform or integrity index holds a session lock while a
        # separate connection rechecks access. Reserve capacity for both.
        extra = min(config.traffic.concurrent_media, CONCURRENT_MEDIA_DERIVATIONS)
        database = Database.for_service(
            config.database_url, "api", connections=config.traffic.concurrent_requests + extra
        )
    else:
        database = Database(config.database_url)
    objects = repository.objects if repository else open_store(config.objects)

    @asynccontextmanager
    async def lifespan(app):
        try:
            if not config.hosted:
                app.state.store.validate_installation()
            with database.read_transaction() as tx:
                one(tx, "SELECT 1 FROM web_shows LIMIT 1")
            if config.hosted:
                import asyncio

                app.state.loop = asyncio.get_running_loop()
            yield
        finally:
            if config.hosted:
                app.state.loop = None
                app.state.metrics.close()
            if repository is None:
                objects.close()
                database.engine.dispose()

    app = FastAPI(
        title="Podgen",
        version="2",
        lifespan=lifespan,
        responses=ERRORS,
        docs_url=None if config.hosted else "/docs",
        redoc_url=None if config.hosted else "/redoc",
    )
    app.state.database, app.state.objects, app.state.config = database, objects, config
    app.state.funding = Funding(config.funding)
    app.state.available = available or worker_available
    handlers(app)
    if config.hosted:
        client = AuthorizationCode(config.provider, config.client_secret, transport=identity_transport)
        app.state.loop = None
        app.state.traffic = Traffic(config.traffic)
        app.state.metrics = HTTPMetrics(database, app.state.traffic)
        app.add_middleware(BrowserBoundary, origin=config.provider.public_origin)
        app.add_middleware(RequestGate, traffic=app.state.traffic, metrics=app.state.metrics)
        app.include_router(auth_routes.accounts(database, objects, config, client))
        api = APIRouter(prefix="/api/workspaces/{project_id}", dependencies=[Depends(workspace_path)])
        api.include_router(auth_routes.workspaces())
    else:
        repo = repository or Repository(database, objects, config.actor, purpose="evaluation")
        api = _local(app, repo, config, voice_library, secrets.token_urlsafe(32))
    api.include_router(_shows(config.hosted))
    api.include_router(casting_routes.routes(hosted=config.hosted))
    api.include_router(episode_routes.routes(hosted=config.hosted))
    app.include_router(api)
    if not config.hosted and config.frontend.is_dir():
        app.mount("/", StaticFiles(directory=config.frontend, html=True), name="frontend")
    describe_browser(app, hosted=config.hosted)
    return app
