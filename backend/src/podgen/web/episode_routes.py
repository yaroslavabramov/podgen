"""Episode HTTP routes. Submission owns writes and the production journal owns state."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse, Response

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production import budget_recovery
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.read_authorization import read_operation

from . import content, episodes, media
from . import editorial as editorial_views
from .contracts import ArchiveInput, CommandInput, EpisodeInput


def routes(store, config, *, available):
    repo = store.repo
    router = APIRouter()

    @router.get("/api/episodes")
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

    @router.post("/api/episodes", status_code=201)
    def create_episode(body: EpisodeInput):
        return episodes.create(store, config, body)

    @router.post("/api/episodes/start", status_code=202)
    def start_episode(body: EpisodeInput):
        if not available():
            return JSONResponse({"code": "background_processor_unavailable"}, status_code=503)
        return episodes.start(store, config, body)

    def journal(identity):
        return ProductionJournal(repo, config.project, identity)

    @router.get("/api/episodes/{identity}")
    def episode(identity: UUID):
        episode_journal = journal(identity)
        head = episode_journal.read()
        view = store.episode_rows(identity=identity)[0]
        return dict(
            view,
            budget_stop=budget_recovery.describe(episode_journal, head)
            if not view["active"] and view["revision"] == head["revision"]
            else None,
            worker_available=available(),
        )

    @router.get("/api/episodes/{identity}/history")
    def history(identity: UUID, before: int = 9223372036854775807):
        journal(identity).read()
        return store.history(identity, before)

    @router.get("/api/episodes/{identity}/editorial")
    def editorial(identity: UUID):
        with read_operation(repo):
            return content.editorial(repo, config.project, journal(identity).read())

    @router.get("/api/episodes/{identity}/plan")
    def plan(identity: UUID):
        with read_operation(repo):
            return editorial_views.plan_view(repo, config.project, journal(identity).read())

    @router.get("/api/episodes/{identity}/script")
    def script(identity: UUID):
        with read_operation(repo):
            return editorial_views.script(repo, config.project, journal(identity).read())

    @router.get("/api/episodes/{identity}/media")
    def media_view(identity: UUID, revision: int):
        row = journal(identity).read()
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        with read_operation(repo):
            return media.describe(repo, config.project, row)

    @router.get("/api/episodes/{identity}/sources")
    def sources(identity: UUID):
        with read_operation(repo):
            return content.sources(repo, config.project, journal(identity).read())

    @router.get("/api/episodes/{identity}/findings")
    def findings(identity: UUID):
        with read_operation(repo):
            return content.findings(repo, config.project, journal(identity).read())

    @router.put("/api/episodes/{identity}/archive")
    def archive(identity: UUID, body: ArchiveInput):
        journal(identity).read()
        store.archive(identity, body.archived)
        return dict(archived=body.archived)

    @router.post("/api/episodes/{identity}/pause")
    def pause(identity: UUID):
        journal(identity).request("paused")
        return store.episode_rows(identity=identity)[0]

    @router.post("/api/episodes/{identity}/commands", status_code=202)
    def command(identity: UUID, body: CommandInput):
        if not available():
            return JSONResponse({"code": "background_processor_unavailable"}, status_code=503)
        return episodes.submit_command(store, config, identity, body)

    @router.api_route("/api/episodes/{identity}/audio", methods=["GET", "HEAD"])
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

    @router.get("/api/episodes/{identity}/download/{kind}")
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

    return router
