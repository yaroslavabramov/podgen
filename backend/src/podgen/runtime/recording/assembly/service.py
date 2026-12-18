from contextlib import closing
from itertools import batched

from podgen.audio.assembly.maps import final_master_map
from podgen.audio.assembly.pcm import concatenate, layout
from podgen.audio.media.processing import master_playback, tools, verify_assembly
from podgen.audio.media.waveform import metadata as waveform_metadata
from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import Conflict, ContractError

from .contracts import prefix
from .joins import publish_assembly
from .prepare import prepare


def _inputs(journal, config, manifest):
    parts = zip(config.part_result_refs, manifest["parts"], strict=True)
    for group in batched(parts, journal.batch_size):
        with journal.read_operation():
            journal.repo.authorize_runtime_many(journal.project, [ref for ref, _ in group])
            for ref, part in group:
                yield journal.repo.read_runtime_blob(
                    journal.project, ref, BlobRef.model_validate(part["audio_blob"])
                )


def build(journal, config, *, samples=None, outcomes=()):
    with journal.lock():
        manifest, completed = prepare(journal, config, samples=samples, outcomes=outcomes)
        key = prefix(config.assembly_id)
        if completed:
            return journal.ref(key + ":result").model_dump(mode="json")
        if manifest["tool_versions"] != tools():
            raise Conflict("assembly_tool_versions_changed_create_new_assembly")
        with closing(_inputs(journal, config, manifest)) as inputs:
            master, proof = concatenate(inputs, pause_targets_ms=manifest.get("pause_targets_ms"))
        metrics = verify_assembly(master, proof)
        playback, normalization, final_metrics = master_playback(
            master, config.preferred_lufs, config.true_peak_dbtp, config.headroom_db
        )
        playback_params, playback_frames = layout(playback)
        rate = proof["sample_rate_hz"]
        playback_rate = playback_params[2]
        source_map = [
            dict(
                row,
                source_result_ref=p["result_ref"],
                source_ref=p["source_ref"],
                source_kind=p.get("source_kind", "comparison_result"),
            )
            for row, p in zip(proof["parts"], manifest["parts"], strict=True)
        ]
        mapping = final_master_map(source_map, rate, playback_rate, playback_frames)
        if final_metrics["sample_frames"] != playback_frames:
            raise ContractError("assembly_final_master_decode_mismatch")
        result = dict(
            contract="audio-evaluation-assembly-result/1",
            assembly_id=str(config.assembly_id),
            comparison_run_id=str(config.comparison_run_id),
            manifest_ref=journal.ref(key + ":manifest").model_dump(mode="json"),
            configuration_hash=manifest["configuration_hash"],
            source_ref=manifest["source_ref"],
            source_script_ref=manifest["source_script_ref"],
            source_script_hash=manifest["source_script_hash"],
            pcm_assembly=proof,
            assembly_metrics=metrics,
            metrics=final_metrics,
            waveform=waveform_metadata(playback),
            frame_map=mapping,
            normalization=dict(
                normalization,
                preferred_lufs=config.preferred_lufs,
                headroom_db=config.headroom_db,
                per_part_gain_applied=False,
            ),
            playback_timebase=dict(
                source_sample_rate_hz=rate,
                source_frames=proof["sample_frames"],
                playback_sample_rate_hz=playback_rate,
                playback_frames=playback_frames,
                conversion="uniform_sample_rate_conversion",
                boundary_rounding="nearest_frame",
            ),
            coverage=manifest["coverage"],
            acoustic_verdict="pending",
            production_ready=False,
        )
        publish_assembly(journal, key + ":result", result, master, playback, config.join_context_seconds)
        return journal.ref(key + ":result").model_dump(mode="json")
