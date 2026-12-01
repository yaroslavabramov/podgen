"""Casting and audition HTTP boundaries, separate from episode controls."""

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import Field

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.evaluation.audio.assembly.subject import resolve
from podgen.runtime.evaluation.audio.journal import AudioJournal

from ..auditions.preparation import prepare
from ..auditions.store import public
from ..input_types import Input, Nonempty
from .compilation import normalize
from .contracts import CastInput
from .presets import MANNERS, RELATIONSHIPS, VERSION


class AuditionInput(Input):
    preset_id: str = Field(min_length=1, max_length=100)
    preset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    audience: Nonempty
    cast: CastInput


class VoiceRequest(Input):
    preset_id: str = Field(min_length=1, max_length=100)
    preset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class Consent(Input):
    confirmation: str = Field(pattern=r"^[0-9a-f]{64}$")


def routes(web, config, voices, auditions, available=lambda: True):
    router = APIRouter(prefix="/api")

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
        with web.repo.database.read_transaction() as tx:
            web.authorize(tx)
        return result

    @router.get("/voices/{identity}")
    def voice(identity: str, preset: str):
        result = voices.public(voices.get(profile(preset), identity))
        with web.repo.database.read_transaction() as tx:
            web.authorize(tx)
        return result

    @router.post("/voices/{identity}/prepare")
    def voice_quote(identity: str, body: VoiceRequest):
        from ..auditions.voice import prepare as prepare_voice

        with web.repo.database.read_transaction() as tx:
            web.authorize(tx, write=True)
        return public(prepare_voice(auditions, config, body.preset_id, body.preset_hash, identity, voices))

    @router.get("/auditions")
    def history(before: UUID | None = None):
        rows = auditions.list(before)
        return dict(
            items=[public(row) for row in rows[:20]],
            next_cursor=str(rows[19]["audition_id"]) if len(rows) > 20 else None,
        )

    @router.post("/auditions/prepare")
    def quote(body: AuditionInput):
        with web.repo.database.read_transaction() as tx:
            web.authorize(tx, write=True)
        return public(prepare(auditions, config, body, voices))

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
        if result.get("kind") == "voice":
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
