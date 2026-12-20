"""The chosen voices read a fixed product-authored text. No model writes the preview."""

from uuid import uuid5

from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.episodes.production.contracts import ProductionConfig
from podgen.runtime.recording.journal import AudioJournal
from podgen.runtime.recording.voice_samples import VoiceSampleConfig, run
from podgen.writing.prompts.text import text as prompt_text

from ..casting.compilation import compile_production, normalize, semantics
from ..jobs import JobStopped

VERSION = "voice-preview/1"
CUTOFF = "2026-12-02"


def lines(language):
    return prompt_text("cast", "preview." + language).splitlines()


def _production(preset, settings, identity):
    production = compile_production(
        preset, settings, run_id=identity, topic="Voice preview", minutes=1, cutoff=CUTOFF
    )
    raw = production.model_dump(mode="json")
    raw["settings"].pop("duration_reference", None)
    raw["settings"].pop("audio_verification", None)
    return type(production).model_validate(raw)


def _specification(production, text):
    hosts = production.hosts.hosts if production.hosts else None
    speakers = [h.speaker_id for h in hosts] if hosts else [production.speaker_label]
    source = SynthesisInput(
        output_language=production.output_language,
        speaker_voices={h.speaker_id: h.voice_id for h in hosts} if hosts else {},
        utterances=[
            dict(
                utterance_id=uuid5(production.run_id, f"utterance:{index}"),
                speaker=speakers[index % len(speakers)],
                text=line,
            )
            for index, line in enumerate(text)
        ],
    )
    profile = production.settings.audio_profile
    return VoiceSampleConfig(profile=profile, source=source, max_cost_usd=profile.reservation_usd)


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
    text = lines(preset.config.output_language)
    fingerprint = digest(dict(version=VERSION, settings=semantic, text=text))
    if not store.web.hosted:
        existing = store.by_fingerprint(fingerprint)
        if existing:
            return existing
        voices.validate(preset, cast)
    identity = uuid5(store.project, str(store.repo.actor_id) + ":" + fingerprint)
    production = _production(preset, settings, identity)
    spec = _specification(production, text).model_dump(mode="json")
    prepared = dict(
        version=VERSION,
        kind="conversation",
        production=production.model_dump(mode="json"),
        configuration=spec,
        max_cost_usd=spec["max_cost_usd"],
    )
    prepared["manifest_hash"] = digest(prepared)
    if store.web.hosted:
        return store.insert(
            identity,
            fingerprint,
            digest(semantic),
            settings,
            prepared,
            validate=lambda tx: voices.validate(preset, cast, tx=tx),
            context_id=body.context_id,
        )
    return store.insert(identity, fingerprint, digest(semantic), settings, prepared)


def execute(store, job, audio_transport=None):
    prepared = job["prepared"]
    if digest({k: v for k, v in prepared.items() if k != "manifest_hash"}) != prepared["manifest_hash"]:
        raise ContractError("audition_preview_inputs_changed")
    production = ProductionConfig.model_validate(prepared["production"])
    spec = VoiceSampleConfig.model_validate(prepared["configuration"])
    if production.run_id != job["audition_id"] or spec != _specification(
        production, lines(production.output_language)
    ):
        raise ContractError("audition_preview_inputs_changed")
    audio = AudioJournal(store.repo, store.project, uuid5(job["audition_id"], "preview-audio"))
    store.progress(job, "recording")
    rendered = run(audio, spec, audio_transport or providers.audio_transport())
    if rendered.result_ref is None:
        if rendered.status == "not_configured":
            raise JobStopped("audition_audio_not_configured")
        raise ContractError("audition_audio_" + rendered.status)
    saved = audio.read(RuntimeRef.model_validate(rendered.result_ref))
    names = {h.speaker_id: h.display_name for h in production.hosts.hosts} if production.hosts else {}
    return dict(
        kind="preview",
        preview_version=VERSION,
        master=rendered.result_ref,
        audio_run_id=str(audio.run_id),
        audio_sha256=saved["blind_audio_blob"]["sha256"],
        utterances=[
            dict(speaker=names.get(u.speaker, u.speaker), text=u.text) for u in spec.source.utterances
        ],
        cost=dict(text_usd="0", audio_usd=str(rendered.committed_usd), invoice_verified=False),
    )
