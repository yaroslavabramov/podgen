"""Same-origin HTTP boundary for the local Podgen installation."""

import secrets
from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production import budget_recovery
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import Database, one
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.read_authorization import read_operation
from podgen.persistence.repository import Repository

from . import content, episodes, media
from . import editorial as editorial_views
from .commands import validate, validate_budget
from .contracts import DEFERRED, ArchiveInput, CommandInput, EpisodeInput, ShowCreate, ShowUpdate
from .store import WebStore
from .worker import Worker


def create_app(config, *, repository=None, start_worker=True, voice_library=None, audition_executor=None):
    repo = repository or Repository(
        Database(config.database_url), FileObjectStore(config.objects), config.actor, purpose="evaluation"
    )
    store = WebStore(repo, config.project)
    csrf = secrets.token_urlsafe(32)
    from functools import partial

    from .auditions.execution import execute as audition_execute
    from .auditions.store import Auditions
    from .casting.routes import routes as casting_routes
    from .casting.routes import validate_show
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
    app.include_router(
        casting_routes(
            store, config, voices, auditions, available=lambda: not start_worker or worker.thread.is_alive()
        )
    )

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

    @app.get("/api/episodes")
    def list_episodes(
        before: UUID | None = None,
        show: UUID | None = None,
        category: Literal["all", "needs", "live", "accepted", "stopped", "archived"] = "all",
        search: str = "",
    ):
        if len(search) > 10000:
            raise ContractError("search_too_long")
        rows = store.episode_rows(
            before=str(before) if before else None, limit=51, show=show, category=category, search=search
        )
        return dict(items=rows[:50], next_cursor=str(rows[49]["run_id"]) if len(rows) > 50 else None)

    @app.post("/api/episodes", status_code=201)
    def create_episode(body: EpisodeInput):
        return episodes.create(store, config, body)

    @app.post("/api/episodes/start", status_code=202)
    def start_episode(body: EpisodeInput):
        if start_worker and not worker.thread.is_alive():
            return JSONResponse({"code": "background_processor_unavailable"}, status_code=503)
        return episodes.start(store, config, body)

    def journal(identity):
        return ProductionJournal(repo, config.project, identity)

    @app.get("/api/episodes/{identity}")
    def episode(identity: UUID):
        episode_journal = journal(identity)
        head = episode_journal.read()
        view = store.episode_rows(identity=identity)[0]
        return dict(
            view,
            budget_stop=budget_recovery.describe(episode_journal, head)
            if not view["active"] and view["revision"] == head["revision"]
            else None,
            worker_available=not start_worker or worker.thread.is_alive(),
        )

    @app.get("/api/episodes/{identity}/history")
    def history(identity: UUID, before: int = 9223372036854775807):
        journal(identity).read()
        return store.history(identity, before)

    @app.get("/api/episodes/{identity}/editorial")
    def editorial(identity: UUID):
        with read_operation(repo):
            return content.editorial(repo, config.project, journal(identity).read())

    @app.get("/api/episodes/{identity}/plan")
    def plan(identity: UUID):
        with read_operation(repo):
            return editorial_views.plan_view(repo, config.project, journal(identity).read())

    @app.get("/api/episodes/{identity}/script")
    def script(identity: UUID):
        with read_operation(repo):
            return editorial_views.script(repo, config.project, journal(identity).read())

    @app.get("/api/episodes/{identity}/media")
    def media_view(identity: UUID, revision: int):
        row = journal(identity).read()
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        with read_operation(repo):
            return media.describe(repo, config.project, row)

    @app.get("/api/episodes/{identity}/sources")
    def sources(identity: UUID):
        with read_operation(repo):
            return content.sources(repo, config.project, journal(identity).read())

    @app.get("/api/episodes/{identity}/findings")
    def findings(identity: UUID):
        with read_operation(repo):
            return content.findings(repo, config.project, journal(identity).read())

    @app.put("/api/episodes/{identity}/archive")
    def archive(identity: UUID, body: ArchiveInput):
        journal(identity).read()
        store.archive(identity, body.archived)
        return dict(archived=body.archived)

    @app.post("/api/episodes/{identity}/pause")
    def pause(identity: UUID):
        journal(identity).request("paused")
        return store.episode_rows(identity=identity)[0]

    @app.post("/api/episodes/{identity}/commands", status_code=202)
    def command(identity: UUID, body: CommandInput):
        if start_worker and not worker.thread.is_alive():
            return JSONResponse({"code": "background_processor_unavailable"}, status_code=503)
        payload = body.model_dump(mode="json", exclude={"command_id", "operation"}, exclude_none=True)
        with repo.database.transaction() as tx:
            store.authorize(tx, write=True)
            previous = one(
                tx,
                "SELECT 1 FROM web_commands WHERE project_id=:p AND command_id=:id",
                p=config.project,
                id=body.command_id,
            )
            # Replays must reach the fingerprint comparison even after the episode advances.
            if not previous:
                episode_journal = journal(identity)
                row = episode_journal.read()
                validate(row, body.operation, payload, paid=config.enable_paid_actions)
                validate_budget(episode_journal, row, body.operation, payload)
            job = store.enqueue(body.command_id, identity, body.operation, payload, tx=tx)
        return {k: job[k] for k in ("command_id", "status", "operation", "error_code")}

    @app.api_route("/api/episodes/{identity}/audio", methods=["GET", "HEAD"])
    def audio(identity: UUID, revision: int, download: bool = False):
        row = journal(identity).read()
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        with read_operation(repo):
            path, blob = content.media_path(repo, config.project, row)
        return FileResponse(
            path,
            media_type="audio/wav",
            filename=f"podgen-{identity}.wav" if download else None,
            headers={"ETag": '"' + blob.sha256 + '"'},
            content_disposition_type="attachment" if download else "inline",
        )

    @app.get("/api/episodes/{identity}/download/{kind}")
    def download(identity: UUID, kind: str, revision: int):
        row = journal(identity).read()
        if row["revision"] != revision or row["status"] != "accepted":
            raise Conflict("download_requires_current_accepted_master")
        if kind == "acceptance":
            return JSONResponse(
                row["progress"]["audio_acceptance"],
                headers={"Content-Disposition": f'attachment; filename="podgen-{identity}-acceptance.json"'},
            )
        if kind == "script":
            with read_operation(repo):
                script = editorial_views.script(repo, config.project, row)
            if script is None:
                raise ContractError("accepted_script_unavailable")
            text = "\n\n".join(f"{u['speaker']}: {u['text']}" for u in script["utterances"]) + "\n"
            return Response(
                text,
                media_type="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="podgen-{identity}-script.txt"'},
            )
        raise AccessDenied()

    if config.frontend.is_dir():
        app.mount("/", StaticFiles(directory=config.frontend, html=True), name="frontend")
    return app
