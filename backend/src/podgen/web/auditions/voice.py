"""A single common text per voice; preparing/reading never submits synthesis."""

from uuid import uuid5

from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.voice_samples import (
    TEXT,
    VoiceSampleConfig,
    run,
)
from podgen.runtime.evaluation.audio.voice_samples import (
    prepare as native_prepare,
)


def prepare(store, config, preset_id, preset_hash, voice_id, voices):
    preset = config.preset(preset_id, preset_hash)
    settings = dict(kind="voice", preset_id=preset_id, preset_hash=preset_hash, voice_id=voice_id)
    fingerprint = digest(dict(version="voice-audition/1", settings=settings, text=TEXT))
    saved = store.by_fingerprint(fingerprint)
    if saved:
        return saved
    voices.get(preset, voice_id)
    identity = uuid5(store.project, str(store.repo.actor_id) + ":" + fingerprint)
    original = preset.config.settings.audio_profile
    raw = original.model_dump(mode="json")
    raw["synthesis"]["voice_id"] = voice_id
    profile = type(original).model_validate(raw)
    source = SynthesisInput(
        utterances=[dict(utterance_id=uuid5(identity, "sample-text"), speaker="Host", text=TEXT)]
    )
    spec = VoiceSampleConfig(profile=profile, source=source, max_cost_usd=profile.reservation_usd)
    journal = AudioJournal(store.repo, store.project, identity)
    with journal.lock():
        manifest = native_prepare(journal, spec)
    prepared = dict(
        version="voice-audition/1",
        kind="voice",
        configuration=spec.model_dump(mode="json"),
        manifest_hash=digest(manifest),
        max_cost_usd=spec.max_cost_usd,
    )
    return store.insert(identity, fingerprint, digest(settings), settings, prepared)


def execute(store, job, transport=None):
    config = VoiceSampleConfig.model_validate(job["prepared"]["configuration"])
    audio = AudioJournal(store.repo, store.project, job["audition_id"])
    result = run(audio, config, transport or providers.audio_transport())
    if result.result_ref is None:
        raise ContractError("voice_sample_" + result.status)
    value = audio.base.read(RuntimeRef.model_validate(result.result_ref))
    store.finish(
        job,
        "completed",
        result=dict(
            kind="voice",
            master=result.result_ref,
            audio_run_id=str(audio.run_id),
            audio_sha256=value["blind_audio_blob"]["sha256"],
            utterances=[dict(speaker="Host", text=TEXT)],
            cost=dict(audio_usd=str(result.committed_usd), text_usd="0", invoice_verified=False),
        ),
    )
