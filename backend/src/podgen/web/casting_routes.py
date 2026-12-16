"""Casting and preview contracts. All media paths use the same authorized reader."""

from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import Field

from podgen.domain.errors import Conflict, ContractError

from . import playback, views
from .auditions.preview_preparation import prepare
from .auditions.store import public
from .casting.contracts import CastInput
from .casting.presets import MANNERS, RELATIONSHIPS, VERSION
from .casting.samples import VoiceSamples
from .context import Configured, Scope
from .funding import Quote
from .input_types import Input, Nonempty
from .route_types import AUDIO, QuoteHash


class AuditionInput(Input):
    context_id: UUID | None = None
    preset_id: str = Field(min_length=1, max_length=100)
    preset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    audience: Nonempty
    cast: CastInput


class Consent(Input):
    confirmation: str = Field(pattern=r"^[0-9a-f]{64}$")


def _profile(ctx, identity):
    if ctx.store.hosted and not ctx.config.presets:
        raise ContractError("workspace_presets_unavailable")
    if identity not in ctx.config.presets:
        raise ContractError("production_preset_changed_or_unavailable")
    return ctx.config.presets[identity]


def routes(*, hosted):
    router = APIRouter(tags=["Casting"])
    preview = views.Preview if hosted else views.LocalPreview

    @router.get("/casting", response_model=views.Suggestions)
    def suggestions(ctx: Scope):
        if not ctx.store.hosted:
            ctx.store.check_access()
        return dict(version=VERSION, manners=MANNERS, relationships=RELATIONSHIPS)

    @router.get("/voices", response_model=views.Voices)
    def catalog(ctx: Configured, preset: str, search: str = "", cursor: str = ""):
        if len(search) > 200 or len(cursor) > 2000:
            raise ContractError("voice_search_too_long")
        profile = _profile(ctx, preset)
        result = ctx.voices.list(profile, search=search, cursor=cursor)
        result["items"] = VoiceSamples(ctx.store).attach(profile, result["items"])
        return result

    @router.get("/voices/{identity}", response_model=views.Voice)
    def voice(ctx: Configured, identity: str, preset: str):
        profile = _profile(ctx, preset)
        result = ctx.voices.public(ctx.voices.get(profile, identity))
        return VoiceSamples(ctx.store).attach(profile, [result])[0]

    @router.get("/voices/{identity}/sample", response_class=Response, responses=AUDIO)
    @router.head("/voices/{identity}/sample", response_class=Response, responses=AUDIO)
    def voice_sample(request: Request, ctx: Configured, identity: str, preset: str):
        return playback.sample(request, ctx.store, VoiceSamples(ctx.store), _profile(ctx, preset), identity)

    @router.get("/auditions", response_model=views.Previews if hosted else views.LocalPreviews)
    def history(ctx: Scope, before: UUID | None = None, context_id: UUID | None = None):
        rows = ctx.auditions.list(before, context_id=context_id)
        return dict(
            items=[public(row) for row in rows[:20]],
            next_cursor=rows[19]["audition_id"] if len(rows) > 20 else None,
        )

    @router.post("/auditions/prepare", response_model=preview)
    def prepare_preview(ctx: Configured, body: AuditionInput):
        if hosted:
            ctx.store.grant.require(write=True)
        else:
            ctx.store.check_access(write=True)
        row = prepare(ctx.auditions, ctx.config, body, ctx.voices)
        if not hosted:
            if body.context_id is not None:
                ctx.auditions.attach(body.context_id, row["audition_id"])
            ctx.store.check_access(write=True)
        return public(row)

    @router.get("/auditions/{identity}", response_model=preview)
    def status(ctx: Scope, identity: UUID):
        return public(ctx.auditions.get(identity))

    if hosted:

        @router.post("/auditions/{identity}/quote", response_model=Quote)
        def quote(ctx: Configured, identity: UUID, body: Consent):
            return ctx.auditions.quote(identity, body.confirmation)

    @router.post("/auditions/{identity}/start", status_code=202, response_model=preview)
    def start(ctx: Configured, identity: UUID, body: Consent, quote_hash: QuoteHash = None):
        if hosted and not quote_hash:
            raise Conflict("quote_required")
        return public(
            ctx.auditions.enqueue(
                identity,
                body.confirmation,
                ctx.config.enable_paid_previews,
                quote_hash=quote_hash,
                available=lambda tx: ctx.available(ctx.store, preview=True, tx=tx),
            )
        )

    if hosted:

        @router.post("/auditions/{identity}/cancel", response_model=preview)
        def cancel_preview(ctx: Scope, identity: UUID, body: Consent):
            return public(ctx.auditions.cancel(identity, expected_confirmation=body.confirmation))

    else:

        @router.post("/auditions/{identity}/cancel", response_model=preview)
        def cancel(ctx: Scope, identity: UUID):
            return public(ctx.auditions.cancel(identity))

    @router.get("/auditions/{identity}/audio", response_class=Response, responses=AUDIO)
    @router.head("/auditions/{identity}/audio", response_class=Response, responses=AUDIO)
    def audio(request: Request, ctx: Scope, identity: UUID):
        return playback.audition(request, ctx.store, ctx.auditions, identity)

    return router
