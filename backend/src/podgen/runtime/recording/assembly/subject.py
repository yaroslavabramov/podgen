from itertools import batched
from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError

from .contracts import prefix


def resolve(journal, ref):
    with journal.read_operation():
        return _resolve(journal, ref)


def _resolve(journal, ref):
    result = journal.read(ref)
    if result.get("contract") != "audio-evaluation-assembly-result/1":
        raise ContractError("fidelity_subject_is_not_assembly")
    try:
        key = prefix(UUID(result["assembly_id"]))
    except (ValueError, KeyError) as error:
        raise ContractError("fidelity_invalid_assembly_identity") from error
    manifest, source = journal.read_many(
        (journal.ref(key + ":manifest"), RuntimeRef.model_validate(result["source_ref"]))
    )
    if (
        not manifest
        or journal.ref(key + ":result") != ref
        or result["comparison_run_id"] != str(journal.run_id)
        or result["manifest_ref"] != journal.ref(key + ":manifest").model_dump(mode="json")
        or result["source_ref"] != manifest["source_ref"]
        or result["coverage"] != manifest["coverage"]
        or not result["coverage"]["full_script"]
        or result["configuration_hash"] != manifest["configuration_hash"]
    ):
        raise ContractError("fidelity_assembly_outside_comparison")
    if (
        source["source_script_hash"] != result["source_script_hash"]
        or source["source_script_ref"] != result["source_script_ref"]
    ):
        raise ContractError("fidelity_assembly_source_mismatch")
    if not source["source"].get("speaker_voices"):
        # Assemblies prepared before the full source carried voices take them from their parts.

        refs = dict.fromkeys(RuntimeRef.model_validate(part["source_ref"]) for part in manifest["parts"])
        refs.pop(RuntimeRef.model_validate(result["source_ref"]), None)
        voices = merged_voices(
            row["source"] for batch in batched(refs, 64) for row in journal.read_many(batch)
        )
        if voices:
            source = dict(source, source=dict(source["source"], speaker_voices=voices))
    return dict(
        kind="assembly",
        audio_ref=ref.model_dump(mode="json"),
        audio_blob=result["master_pcm_blob"],
        decoded_ref=None,
        audio_variant="assembled_final_playback_pcm",
        playback_audio_blob=result["playback_audio_blob"],
        playback_normalization=result["normalization"],
        source_ref=result["source_ref"],
        source=source,
        profile=manifest["profile"],
        result=result,
    )


def merged_voices(sources):
    """The one voice of each dialogue speaker across the parts; a solo episode has none."""
    voices = {}
    for source in sources:
        for speaker, voice in source.get("speaker_voices", {}).items():
            if voices.setdefault(speaker, voice) != voice:
                raise ContractError("assembly_speaker_voice_conflict")
    return voices
