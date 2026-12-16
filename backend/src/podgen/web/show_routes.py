"""Show creation is keyed by the submitted ID. Updates require the current revision."""

from uuid import UUID

from fastapi import APIRouter, Request

from . import library, views
from .casting.compilation import clean_suggestions, require_format
from .context import Configured, workspace_read
from .contracts import ShowCreate, ShowUpdate


class HostedShowCreate(ShowCreate):
    show_id: UUID


def _save(ctx, body, identity, expected=None):
    cast = clean_suggestions(body.cast) if body.cast is not None else None
    value = body.model_copy(update={"cast": cast}).model_dump(
        mode="json", exclude={"show_id", "expected_revision"}
    )

    def validate(tx):
        preset = ctx.config.preset(body.preset_id, body.preset_hash)
        if cast is not None:
            require_format(preset, cast)
            ctx.voices.validate(preset, cast, tx=tx)

    if ctx.store.hosted:
        return ctx.store.save_show(value, identity, expected, validate=validate)
    # Local operators may use provider discovery. Do that outside the write.
    ctx.store.check_access(write=True)
    validate(None)
    return ctx.store.save_show(value, identity, expected)


def routes(*, hosted):
    router = APIRouter(tags=["Shows"])
    create_contract = HostedShowCreate if hosted else ShowCreate

    @router.get("/shows", response_model=list[views.Show])
    def shows(request: Request):
        with workspace_read(request) as (ctx, tx):
            return library.shows(tx, ctx.store.project, ctx.store.repo.actor_id)

    @router.post("/shows", status_code=201, response_model=views.Show)
    def add_show(ctx: Configured, body: create_contract):
        return _save(ctx, body, body.show_id)

    @router.put("/shows/{identity}", response_model=views.Show)
    def update_show(ctx: Configured, identity: UUID, body: ShowUpdate):
        return _save(ctx, body, identity, body.expected_revision)

    return router
