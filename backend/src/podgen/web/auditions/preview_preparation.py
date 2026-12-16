"""Hosted admission stores a reproducible order. Local previews keep the original /2 manifest."""

from uuid import uuid5

from podgen.audio.synthesis import speech
from podgen.domain import cost_budget
from podgen.domain.canonical import digest
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation.profiles import load_profile
from podgen.runtime.evaluation.recording_contract import WIRE
from podgen.writing.prompts.snapshot import instruction_snapshot

from ..casting.compilation import compile_production, normalize, semantics
from . import preview_native as native
from . import preview_scene, story
from .preview_native import VERSION


def _production(preset, settings, identity):
    production = compile_production(
        preset,
        settings,
        run_id=identity,
        topic="A fictional coffee stop and a missed train",
        minutes=preview_scene.SECONDS / 60,
        cutoff=story.CUTOFF,
    )
    raw = production.model_dump(mode="json")
    raw["settings"].pop("duration_reference", None)
    raw["settings"].pop("audio_verification", None)
    return type(production).model_validate(raw)


def _local_fingerprint(preset, semantic):
    return digest(
        dict(
            version=VERSION,
            settings=semantic,
            scene=preview_scene.VERSION,
            story=story.VERSION,
            prompts=native.prompts(preset.config),
            recording_wire=WIRE,
            **speech.pin(preset.config.hosts),
        )
    )


@instruction_snapshot()
def prepare(store, config, body, voices):
    preset = config.preset(body.preset_id, body.preset_hash)
    cast = normalize(preset, body.cast)
    settings = dict(
        preset_id=preset.id,
        preset_hash=preset.fingerprint,
        cast=cast.model_dump(mode="json"),
        audience=body.audience,
    )
    semantic = dict(settings, cast=semantics(cast))
    generation = Repository(
        store.repo.database, store.repo.objects, store.repo.actor_id, purpose="generation"
    )
    if store.web.hosted:
        template = _production(preset, settings, preset.config.run_id)
        order, _ = native.order(generation, store.project, template)
        fingerprint = digest(dict(settings=semantic, order=order))
        identity = uuid5(store.project, str(store.repo.actor_id) + ":" + fingerprint)
        production = template.model_copy(update={"run_id": identity})
        prepared = dict(order, production=production.model_dump(mode="json"))
        prepared["manifest_hash"] = digest(prepared)
        return store.insert(
            identity,
            fingerprint,
            digest(semantic),
            settings,
            prepared,
            validate=lambda tx: voices.validate(preset, cast, tx=tx),
            context_id=body.context_id,
        )

    fingerprint = _local_fingerprint(preset, semantic)
    existing = store.by_fingerprint(fingerprint)
    if existing:
        return existing
    voices.validate(preset, cast)
    identity = uuid5(store.project, str(store.repo.actor_id) + ":" + fingerprint)
    production = _production(preset, settings, identity)
    original = load_profile(generation, store.project, production.settings.writer_profile_ref, "draft")
    manifest = native.admit(store, production, native.writer_payload(original), VERSION)
    prepared = dict(
        version=VERSION,
        kind="conversation",
        **speech.pin(production.hosts),
        production=production.model_dump(mode="json"),
        command=manifest["command"],
        scene=native.scene(production),
        max_cost_usd=native.maximum(production, cost_budget.active(manifest)),
    )
    prepared["manifest_hash"] = digest(prepared)
    return store.insert(identity, fingerprint, digest(semantic), settings, prepared)
