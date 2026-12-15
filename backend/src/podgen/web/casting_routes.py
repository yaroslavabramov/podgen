"""Casting and audition HTTP boundaries, separate from episode controls."""

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import Field

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.evaluation.audio.assembly.subject import resolve
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.web.auditions.preview_preparation import prepare
from podgen.web.auditions.store import public
from podgen.web.casting.compilation import normalize
from podgen.web.casting.contracts import CastInput
from podgen.web.casting.presets import MANNERS, RELATIONSHIPS, VERSION
from podgen.web.casting.samples import VoiceSamples
from podgen.web.input_types import Input, Nonempty


class AuditionInput(Input):
    context_id: UUID | None = None
    preset_id: str = Field(min_length=1, max_length=100)
    preset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    audience: Nonempty
    cast: CastInput


class Consent(Input):
    confirmation: str = Field(pattern=r"^[0-9a-f]{64}$")


def routes(web, config, voices, auditions, available=lambda: True):
    router = APIRouter(prefix="/api")
    samples = VoiceSamples(web)

    def profile(identity):
        with web.repo.database.read_transaction() as tx:
            web.authorize(tx)
        if identity not in config.presets:
            raise ContractError("production_preset_changed_or_unavailable")
        return config.presets[identity]

    @router.get("/casting")
    def suggestions():
        with web.repo.database.read_transaction() as tx:
            web.authorize(tx)
        return dict(version=VERSION, manners=MANNERS, relationships=RELATIONSHIPS)

    @router.get("/voices")
    def catalog(preset: str, search: str = "", cursor: str = ""):
        if len(search) > 200 or len(cursor) > 2000:
            raise ContractError("voice_search_too_long")
        result = voices.list(profile(preset), search=search, cursor=cursor)
        result["items"] = samples.attach(profile(preset), result["items"])
        return result

    @router.get("/voices/{identity}")
    def voice(identity: str, preset: str):
        result = voices.public(voices.get(profile(preset), identity))
        return samples.attach(profile(preset), [result])[0]

    @router.get("/voices/{identity}/sample")
    def voice_sample(identity: str, preset: str):
        blob = samples.blob(profile(preset), identity)
        path = web.repo.objects._path(web.project, blob.storage_key)
        if path.stat().st_size != blob.byte_length:
            raise ContractError("blob_integrity_error")
        return FileResponse(path, media_type=blob.media_type, headers={"ETag": '"' + blob.sha256 + '"'})

    @router.get("/auditions")
    def history(before: UUID | None = None, context_id: UUID | None = None):
        rows = auditions.list(before, context_id=context_id)
        return dict(
            items=[public(row) for row in rows[:20]],
            next_cursor=str(rows[19]["audition_id"]) if len(rows) > 20 else None,
        )

    @router.post("/auditions/prepare")
    def quote(body: AuditionInput):
        with web.repo.database.read_transaction() as tx:
            web.authorize(tx, write=True)
        row = prepare(auditions, config, body, voices)
        if body.context_id is not None:
            auditions.attach(body.context_id, row["audition_id"])
        return public(row)

    @router.get("/auditions/{identity}")
    def status(identity: UUID):
        return public(auditions.get(identity))

    @router.post("/auditions/{identity}/start", status_code=202)
    def start(identity: UUID, body: Consent):
        if not available():
            raise Conflict("worker_unavailable")
        return public(auditions.enqueue(identity, body.confirmation, config.enable_paid_previews))

    @router.get("/auditions/{identity}/audio")
    def audio(identity: UUID):
        row = auditions.get(identity)
        if row["status"] != "completed" or not row["result"]:
            raise Conflict("audition_not_completed")
        result = row["result"]
        journal = AudioJournal(web.repo, web.project, UUID(result["audio_run_id"]))
        if result.get("kind") in ("voice", "preview"):
            saved = journal.base.read(RuntimeRef.model_validate(result["master"]))
            if saved.get("contract") != "audio-sample-result/1":
                raise Conflict("audition_audio_binding_changed")
            blob = BlobRef.model_validate(saved["blind_audio_blob"])
        else:
            subject = resolve(journal, RuntimeRef.model_validate(result["master"]))
            blob = BlobRef.model_validate(subject["audio_blob"])
        if blob.sha256 != result["audio_sha256"]:
            raise Conflict("audition_audio_binding_changed")
        path = web.repo.objects._path(web.project, blob.storage_key)
        if path.stat().st_size != blob.byte_length:
            raise ContractError("blob_integrity_error")
        return FileResponse(path, media_type="audio/wav", headers={"ETag": '"' + blob.sha256 + '"'})

    return router


def validate_show(config, voices, body):
    preset = config.preset(body.preset_id, body.preset_hash)
    if body.cast is None:
        return body
    cast = normalize(preset, body.cast)
    voices.validate(preset, cast)
    return body.model_copy(update={"cast": cast})
