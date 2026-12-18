from podgen.audio.assembly import pauses
from podgen.audio.media.processing import tools
from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.recording.snapshots import schema_bytes

from .contracts import prefix
from .source import prepare_sources


def prepare(journal, config, *, samples=None, outcomes=()):
    if journal.run_id != config.comparison_run_id:
        raise ContractError("assembly_wrong_comparison_run")
    key = prefix(config.assembly_id)
    raw = config.model_dump(mode="json")
    with journal.read_operation():
        saved, result = journal.get_many([key + ":manifest", key + ":result"])
        if saved:
            if saved["configuration_hash"] != digest(raw):
                raise Conflict("assembly_configuration_changed")
            return saved, result is not None
        if result is not None:
            raise ContractError("assembly_missing_manifest")
        full, parts = prepare_sources(journal, config, samples=samples, outcomes=outcomes)
    source_ref = journal.ref(key + ":source")
    bindings = config.bindings
    manifest = dict(
        contract="audio-evaluation-assembly-manifest/1",
        configuration=raw,
        configuration_hash=digest(raw),
        source_ref=source_ref.model_dump(mode="json"),
        source_script_ref=full["source_script_ref"],
        source_script_hash=full["source_script_hash"],
        comparison_manifest_ref=journal.ref("manifest").model_dump(mode="json"),
        profile=parts[0]["profile"],
        direction=full["source"]["direction"],
        parts=[
            dict(
                result_ref=ref.model_dump(mode="json"),
                source_kind=bindings[index].kind,
                source_ref=p["source_ref"],
                decoded_ref=p["decoded_ref"],
                audio_blob=p["audio_blob"],
                selectors=p["source"]["selectors"],
            )
            for index, (ref, p) in enumerate(zip(config.part_result_refs, parts, strict=True))
        ],
        tool_versions=tools(),
        coverage=dict(
            full_script=True,
            utterances=len(full["source"]["utterances"]),
            duplicates=[],
            gaps=[],
            basis="source_selections_and_complete_pcm_parts",
            spoken_word_fidelity="pending",
        ),
        production_ready=False,
    )

    if config.join_policy == pauses.VERSION:
        manifest["pause_targets_ms"] = pauses.targets(p["source"]["source"]["utterances"] for p in parts)

    def attach(blobs):
        return {
            key + ":source": full,
            key + ":manifest": dict(manifest, config_schema_blob=blobs[0]),
        }

    records = journal.put_media([schema_bytes(type(config))], attach)
    return records[key + ":manifest"], False
