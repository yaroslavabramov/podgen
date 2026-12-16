"""Workspace-scoped library, commands and read-only public episode views."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production import budget_recovery
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.read_authorization import read_connection, read_operation

from . import commands, content, editorial, episodes, library, media, playback
from . import episode_views as views
from .context import Configured, Scope, workspace_read
from .contracts import ArchiveInput, CommandInput, EpisodeInput, HostedCommandInput, HostedEpisodeInput
from .funding import Quote, continuation
from .input_types import Input
from .jobs.notifications import episode_lanes
from .route_types import AUDIO, QuoteHash


class PauseInput(Input):
    """Send the most recent command ID, or null if the episode has never been queued."""

    expected_command_id: UUID | None


def _journal(store, identity):
    return ProductionJournal(store.repo, store.project, identity)


def _content_head(store, identity):
    with read_connection(store.repo) as tx:
        store.authorize(tx)
        return _journal(store, identity).read(tx=tx)


def _content(ctx, identity, projector):
    store = ctx.store
    with read_operation(store.repo):
        row = _content_head(store, identity)
        result = projector(store.repo, store.project, row)
    if store.hosted:
        store.check_access()
    return result


def _detail(request, identity):
    with workspace_read(request) as (ctx, tx):
        store = ctx.store
        rows = library.page(
            tx, store.project, store.repo.actor_id, identity=identity, limit=1, lanes=episode_lanes(store)
        )
        if not rows:
            raise AccessDenied()
        row = rows[0]
        if not row["active"] and budget_recovery.may_be_stopped(row["phase"], row["error_code"]):
            journal = _journal(store, identity)
            head = journal.read(tx=tx)
        else:
            head = None
    stop = (
        budget_recovery.describe(journal, head, include_retry_cost=store.hosted) if head is not None else None
    )
    if head is not None and store.hosted:
        with store.repo.database.read_transaction() as tx:
            store.authorize(tx)
            if stop is not None:
                stop["can_continue"] = ctx.config.enable_paid_actions and continuation.available(
                    tx, store, identity, stop
                )
    return dict(row, budget_stop=stop)


def routes(*, hosted):
    router = APIRouter(prefix="/episodes", tags=["Episodes"])
    episode_model = views.Episode if hosted else views.LocalEpisode
    episode_input = HostedEpisodeInput if hosted else EpisodeInput
    command_input = HostedCommandInput if hosted else CommandInput

    @router.get("", response_model=views.Page if hosted else views.LocalPage)
    def list_episodes(
        request: Request,
        before: UUID | None = None,
        show: UUID | None = None,
        category: Literal["all", "needs", "live", "accepted", "stopped", "archived"] = "all",
        search: str = "",
    ):
        if len(search) > 10000:
            raise ContractError("search_too_long")
        with workspace_read(request) as (ctx, tx):
            rows = library.page(
                tx,
                ctx.store.project,
                ctx.store.repo.actor_id,
                before=before,
                limit=51,
                show=show,
                category=category,
                search=search,
            )
        return dict(items=rows[:50], next_cursor=rows[49]["run_id"] if len(rows) > 50 else None)

    @router.post("", status_code=201, response_model=episode_model)
    def create_episode(ctx: Configured, body: episode_input):
        return episodes.create(ctx.store, ctx.config, body)

    if hosted:

        @router.post("/start/quote", response_model=Quote)
        def quote_start(ctx: Configured, body: HostedEpisodeInput):
            return episodes.quote_start(ctx.store, ctx.config, body)

        @router.post("/{identity}/commands/quote", response_model=Quote)
        def quote_command(ctx: Configured, identity: UUID, body: HostedCommandInput):
            return episodes.quote_command(ctx.store, ctx.config, identity, body)

    @router.post("/start", status_code=202, response_model=episode_model)
    def start_episode(ctx: Configured, body: episode_input, quote_hash: QuoteHash = None):
        return episodes.start(ctx.store, ctx.config, body, available=ctx.available, quote_hash=quote_hash)

    @router.get("/{identity}", response_model=views.Detail if hosted else views.LocalDetail)
    def episode(request: Request, identity: UUID):
        return _detail(request, identity)

    @router.get("/{identity}/history", response_model=list[views.Milestone])
    def history(request: Request, identity: UUID, before: int = Query(default=2**63 - 1, ge=0, lt=2**63)):
        with workspace_read(request) as (ctx, tx):
            return library.history(tx, ctx.store.project, ctx.store.repo.actor_id, identity, before)

    if not hosted:

        @router.get("/{identity}/editorial", response_model=dict)
        def editorial_archive(ctx: Scope, identity: UUID):
            return _content(ctx, identity, content.editorial)

    @router.get("/{identity}/plan", response_model=views.Plan | None)
    def plan(ctx: Scope, identity: UUID):
        return _content(ctx, identity, editorial.plan_view)

    @router.get("/{identity}/script", response_model=views.Script | None)
    def script(ctx: Scope, identity: UUID):
        return _content(ctx, identity, editorial.script)

    @router.get("/{identity}/media", response_model=views.Media)
    def media_view(ctx: Scope, identity: UUID, revision: int):
        store = ctx.store
        row = _journal(store, identity).read()
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        return media.describe(store.repo, store.project, row, check_scope=store.authorize)

    @router.get("/{identity}/sources", response_model=views.Sources)
    def sources(ctx: Scope, identity: UUID):
        return _content(ctx, identity, content.sources)

    if hosted:

        @router.get("/{identity}/findings", response_model=views.Findings)
        def findings(ctx: Scope, identity: UUID, revision: int | None = Query(default=None, ge=0)):
            """Match revision to the playing master and use it as expected_revision for repairs.

            Confirm all selected findings together. Once a replacement is published,
            only the latest batch of new takes can be repaired again.
            """
            store = ctx.store
            with read_operation(store.repo):
                row = _content_head(store, identity)
                if revision is not None and row["revision"] != revision:
                    raise Conflict("episode_master_changed_reload_before_playback")
                result = content.findings(store.repo, store.project, row, funding=store.funding)
            # A retry can reuse every candidate ID while replacing its audio and timing.
            with store.repo.database.read_transaction() as tx:
                store.authorize_episode(tx, identity, row["revision"])
            return dict(result, revision=row["revision"])

    else:

        @router.get("/{identity}/findings", response_model=views.LocalFindings)
        def findings(ctx: Scope, identity: UUID):
            return _content(ctx, identity, content.findings)

    @router.put("/{identity}/archive", response_model=ArchiveInput)
    def archive(ctx: Scope, identity: UUID, body: ArchiveInput):
        ctx.store.archive(identity, body.archived)
        return body

    if hosted:

        @router.post("/{identity}/pause", response_model=episode_model)
        def pause_episode(ctx: Scope, identity: UUID, body: PauseInput):
            commands.pause(ctx.store, identity, expected_command_id=body.expected_command_id)
            return ctx.store.episode_rows(identity=identity)[0]

    else:

        @router.post("/{identity}/pause", response_model=episode_model)
        def pause(ctx: Scope, identity: UUID):
            commands.pause(ctx.store, identity)
            return ctx.store.episode_rows(identity=identity)[0]

    @router.post(
        "/{identity}/commands",
        status_code=202,
        response_model=views.Command if hosted else views.LocalCommand,
    )
    def command(ctx: Configured, identity: UUID, body: command_input, quote_hash: QuoteHash = None):
        return episodes.submit_command(
            ctx.store, ctx.config, identity, body, quote_hash=quote_hash, available=ctx.available
        )

    @router.get("/{identity}/audio", response_class=Response, responses=AUDIO)
    @router.head("/{identity}/audio", response_class=Response, responses=AUDIO)
    def audio(request: Request, ctx: Scope, identity: UUID, revision: int, download: bool = False):
        return playback.episode(request, ctx.store, identity, revision, download)

    @router.get(
        "/{identity}/download/{kind}",
        response_class=Response,
        responses={
            200: {
                "description": "Accepted script or acceptance record",
                "content": {"text/plain": {"schema": {"type": "string"}}, "application/json": {}},
            }
        },
    )
    def download(ctx: Scope, identity: UUID, kind: Literal["script", "acceptance"], revision: int):
        store = ctx.store
        row = _journal(store, identity).read()
        if row["revision"] != revision or row["status"] != "accepted":
            raise Conflict("download_requires_current_accepted_master")
        if kind == "acceptance":
            acceptance = row["progress"]["audio_acceptance"]
            if store.hosted:
                acceptance = views.Acceptance.model_validate(acceptance).model_dump(mode="json")
            store.check_access()
            return JSONResponse(
                acceptance,
                headers={"Content-Disposition": f'attachment; filename="podgen-{identity}-acceptance.json"'},
            )
        with read_operation(store.repo):
            script = editorial.script(store.repo, store.project, row)
        if script is None:
            raise ContractError("accepted_script_unavailable")
        text = "\n\n".join(f"{u['speaker']}: {u['text']}" for u in script["utterances"]) + "\n"
        store.check_access()
        return Response(
            text,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="podgen-{identity}-script.txt"'},
        )

    return router
