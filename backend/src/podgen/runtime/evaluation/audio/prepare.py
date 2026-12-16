from itertools import batched
from uuid import uuid5

from podgen.audio.media.processing import tools
from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.audio.synthesis.registry import adapter
from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict

from .source import approved_source, import_fragment, outcome_index


def _sources(journal, fragments, outcomes):
    inputs, entries = {}, {}
    descriptors = outcome_index(outcomes)
    for group in batched(fragments, journal.batch_size):
        references = dict.fromkeys(fragment.outcome_ref for fragment in group)
        approved = {ref: approved_source(journal, ref, descriptors) for ref in references}
        entries = {}
        for fragment in group:
            key = "source:" + fragment.fragment_id
            value = import_fragment(fragment, approved[fragment.outcome_ref])
            entries[key] = value
            inputs[fragment.fragment_id] = dict(ref=journal.ref(key).model_dump(mode="json"), value=value)
        if len(entries) == journal.batch_size:
            journal.put_many(entries)
            entries = {}
    # The final partial page and the manifest share a commit. Full pages
    # remain resumable if request preparation fails before the manifest.
    return inputs, entries


def prepare(journal, config, *, outcomes=()):
    raw = config.model_dump(mode="json")
    saved = journal.get("manifest")
    if saved:
        if saved["actor_id"] != str(journal.repo.actor_id):
            raise AccessDenied()
        if saved["configuration_hash"] != digest(raw):
            raise Conflict("audio_run_configuration_changed")
        return saved
    versions = tools()
    inputs, pending = _sources(journal, config.fragments, outcomes)
    cells = []
    for profile in config.profiles:
        port = adapter(profile.synthesis.provider)
        for fragment in config.fragments:
            source = inputs[fragment.fragment_id]
            request = port.prepare(
                profile.synthesis, SynthesisInput.model_validate(source["value"]["source"])
            )
            cell_id = str(uuid5(config.run_id, f"audio-sample:{profile.profile_id}:{fragment.fragment_id}"))
            cells.append(
                dict(
                    cell_id=cell_id,
                    profile_id=profile.profile_id,
                    fragment_id=fragment.fragment_id,
                    source_ref=source["ref"],
                    request=request.model_dump(mode="json"),
                )
            )
    availability = [
        dict(
            provider=provider,
            configured_profiles=sum(p.synthesis.provider == provider for p in config.profiles),
            expected_profiles=config.voice_counts[provider],
            status="profiles_configured"
            if sum(p.synthesis.provider == provider for p in config.profiles) == config.voice_counts[provider]
            else "not_configured",
        )
        for provider in config.providers
    ]
    manifest = dict(
        contract=getattr(config, "manifest_contract", "audio-comparison-manifest/1"),
        actor_id=str(journal.repo.actor_id),
        tool_versions=versions,
        purpose="evaluation",
        production_ready=False,
        semantic_acceptance=False,
        configuration=raw,
        configuration_hash=digest(raw),
        cells=cells,
        availability=availability,
        expected_samples=config.expected_samples,
        source_refs={key: value["ref"] for key, value in inputs.items()},
        processing_contract=getattr(config, "processing_contract", "ffmpeg-lossless-comparison/1"),
    )
    journal.put_many({**pending, "manifest": manifest})
    return manifest
