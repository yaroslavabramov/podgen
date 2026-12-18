"""Full ordered rendering using the existing synthesis, attempt and assembly owners."""

from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field

from podgen.audio.assembly.maps import recognition_ranges
from podgen.audio.synthesis import speech
from podgen.domain.contracts.common import DecimalString, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.reading_validation import read_descriptor
from podgen.runtime.editorial.reading_workflow import outcome_ref
from podgen.runtime.recording.assembly.contracts import AssemblyConfig
from podgen.runtime.recording.assembly.service import build
from podgen.runtime.recording.attempts import OperationLedger, execute_sample
from podgen.runtime.recording.contracts import Fragment, TargetedComparisonConfig
from podgen.runtime.recording.journal import AudioJournal
from podgen.runtime.recording.prepare import prepare
from podgen.runtime.recording.results import ASSEMBLY_INPUT

from .recognition import audit_config, render_id, verify
from .recognition import retry_recognition as retry_recognition
from .speech_parts import KEY as PARTITION_KEY
from .speech_parts import limits_for, partition


class FullRenderConfig(TargetedComparisonConfig):
    contract: Literal["episode-audio-render/1"] = "episode-audio-render/1"
    max_verification_usd: DecimalString | None = None
    fragments: list[Fragment] = Field(min_length=1, max_length=4096)

    @property
    def manifest_contract(self):
        return "episode-audio-render-manifest/1"

    @property
    def processing_contract(self):
        return ASSEMBLY_INPUT


def configuration(config, outcome, script, *, speech_projection=None, partition_version=None):
    profile = config.settings.audio_profile
    provider = profile.synthesis.provider
    voices = {host.speaker_id: host.voice_id for host in config.hosts.hosts} if config.hosts else None
    parts = partition(
        script,
        outcome,
        config.settings.audio_max_part_characters,
        voices,
        speech_projection=speech_projection,
        limits=limits_for(provider, partition_version),
    )
    return FullRenderConfig(
        run_id=render_id(config),
        providers=[provider],
        profiles=[profile],
        fragments=parts,
        expected_voices_per_provider={provider: 1},
        max_cost_usd=config.settings.audio_max_cost_usd,
        max_verification_usd=config.settings.audio_verification.max_cost_usd
        if config.settings.audio_verification
        else None,
        request_timeout_seconds=900,
        blind_seed=0,
    )


def render(
    parent, config, progress, transport, recognition_transport=None, *, recognition_retry=None, validated=None
):
    writing_run = UUID(progress["writing_run_id"])
    outcome = outcome_ref(writing_run)
    if outcome != RuntimeRef.model_validate(progress["outcome_ref"]):
        raise ContractError("episode_audio_outcome_mismatch")
    if validated is None:
        validated = read_descriptor(WritingJournal(parent.repo, parent.project), writing_run)
    elif validated.run_id != writing_run:
        raise ContractError("episode_audio_outcome_mismatch")
    checked = validated.outcome if validated else None
    if checked is None or checked["status"] != "keep":
        raise ContractError("episode_audio_requires_native_keep_outcome")
    from .short_script import require_release

    require_release(progress, checked)
    render_config = configuration(
        config,
        outcome,
        checked["output"],
        speech_projection=progress.get(speech.KEY),
        partition_version=progress.get(PARTITION_KEY),
    )
    audio = AudioJournal(parent.repo, parent.project, render_config.run_id)
    with audio.lock():
        manifest = prepare(audio, render_config, outcomes=[validated])
        ledger = OperationLedger(audio, manifest)
        refs, samples = [], []
        for cell in manifest["cells"]:
            result = _sample(audio, manifest, cell, render_config, transport, ledger)
            refs.append(RuntimeRef.model_validate(result.result_ref))
            samples.append(result)
    assembly = AssemblyConfig(
        assembly_id=uuid5(config.run_id, "audio-assembly/1"),
        comparison_run_id=audio.run_id,
        part_result_refs=refs,
        join_policy=progress.get("audio_join_policy"),
    )
    ref = build(audio, assembly, samples=samples, outcomes=[validated])
    verification = config.settings.audio_verification
    if verification is None:
        return audio, assembly, ref, None
    # Review and finding-based repair need a recognition of exactly the master the user hears,
    # so each assembled master is recognized once; a resumed run reuses the saved result.
    audits, derived = [], None
    for round_index in range(verification.max_repair_rounds + 1):
        if round_index == 0:
            audit, report = verify(
                audio,
                config,
                verification,
                dict(kind="assembly", ref=ref),
                "audio-verification/1:0",
                recognition_transport,
                retry=recognition_retry,
            )
            audits.append(str(audit))
        else:
            audit, report = derived, _report(audio, derived)
        repairs = [c for c in report["candidates"] if c["review_route"] == "automatic_repair"]
        if not repairs:
            routes = [candidate["review_route"] for candidate in report["candidates"]]
            summary = dict(
                contract="episode-audio-verification/3",
                audits=audits,
                final_audit_id=str(audit),
                master=dict(kind="assembly", ref=ref),
                repair_rounds=round_index,
                **{
                    r: routes.count(r)
                    for r in ("automatic_repair", "user_confirmation", "recognition_variant")
                },
            )
            return audio, assembly, ref, summary
        if round_index == verification.max_repair_rounds:
            break
        frame_map = audio.repo.get_runtime(audio.project, RuntimeRef.model_validate(ref))["frame_map"]
        ranges = list(recognition_ranges(frame_map))
        affected = sorted(
            {
                position
                for candidate in repairs
                for position, (first, last) in enumerate(ranges)
                # The review clip is padded on both sides; the heard words are not.
                if first < candidate["audio_range"]["end_frame"] - candidate["audio_range"]["margin_frames"]
                and candidate["audio_range"]["start_frame"] + candidate["audio_range"]["margin_frames"] < last
            }
        )
        reason = f"fidelity_automatic_repair:{audit}"
        with audio.lock():
            for position in affected:
                cell = manifest["cells"][position]
                retaken = any(row["prepared"].get("reason") == reason for row in ledger.rows[cell["cell_id"]])
                _sample(audio, manifest, cell, render_config, transport, ledger, None if retaken else reason)
                # The sample descriptor names the baseline take; the new master uses the repair take.
                take = next(
                    row["take"]
                    for row in ledger.rows[cell["cell_id"]]
                    if row["prepared"].get("reason") == reason
                )
                result = ledger.result(cell, "completed", take=take)
                if result.result_ref is None:
                    raise ContractError("episode_audio_repair_take_unusable")
                refs[position], samples[position] = RuntimeRef.model_validate(result.result_ref), result
        # Only re-synthesized parts are recognized; the new master's recognition is composed.
        parts = {}
        for position in affected:
            parts[position], _ = verify(
                audio,
                config,
                verification,
                dict(kind="comparison_result", ref=refs[position]),
                f"audio-verification/1:{round_index + 1}:part:{position}",
                recognition_transport,
                retry=recognition_retry,
            )
            audits.append(str(parts[position]))
        assembly = AssemblyConfig(
            assembly_id=uuid5(config.run_id, f"audio-assembly/1:repair:{round_index + 1}"),
            comparison_run_id=audio.run_id,
            part_result_refs=refs,
            join_policy=assembly.join_policy,
        )
        ref = build(audio, assembly, samples=samples, outcomes=[validated])
        derived = _derive(audio, config, verification, ref, round_index + 1, audit, frame_map, parts)
        audits.append(str(derived))
    raise ContractError("episode_audio_repair_exhausted")


def _sample(audio, manifest, cell, config, transport, ledger, retake_reason=None):
    result = execute_sample(
        audio, manifest, cell, config, transport, retake_reason=retake_reason, operation_ledger=ledger
    )
    if result.status != "completed":
        raise ContractError("episode_audio_" + result.status)
    return result


def _report(audio, audit_id):
    from podgen.runtime.recording.fidelity.processing import revisions

    return [row for row in revisions(audio, audit_id) if row["result"]][-1]["result"]["report"]


def _recognition(audio, audit_id):
    from podgen.audio.recognition.contracts import Recognition
    from podgen.runtime.recording.fidelity.processing import revisions

    row = [row for row in revisions(audio, audit_id) if row["result"]][-1]
    return Recognition.model_validate(audio.get(row["key"] + ":recognition")["output"])


def _derive(audio, config, settings, ref, round_index, previous, previous_map, parts):
    """Recognition of a reassembled master from the previous master's words and the new parts' words."""
    from podgen.audio.recognition.contracts import Recognition
    from podgen.runtime.recording.fidelity.processing import derive

    assembled = audio.repo.get_runtime(audio.project, RuntimeRef.model_validate(ref))
    rate = assembled["normalization"]["sample_rate_hz"]
    old = _recognition(audio, previous)
    segments = []
    ranges = recognition_ranges(previous_map)
    for position, (part, (first, last)) in enumerate(zip(assembled["frame_map"], ranges, strict=True)):
        start = part["master_start_frame"] / rate
        if position in parts:
            words = [(s.text, s.start, s.end) for s in _recognition(audio, parts[position]).segments]
        else:
            before = previous_map[position]
            origin = before["master_start_frame"] / rate
            low, high = first / rate, last / rate
            words = [
                (s.text, s.start - origin, s.end - origin)
                for s in old.segments
                if low <= (s.start + s.end) / 2 < high
            ]
        segments.extend(
            dict(text=text, start=max(0, a + start), end=max(0, b + start)) for text, a, b in words
        )
    composed = Recognition(
        text=" ".join(segment["text"] for segment in segments),
        duration=assembled["frame_map"][-1]["master_end_frame"] / rate,
        segments=segments,
        request_id="derived",
    )
    name = f"audio-verification/1:{round_index}"
    audit = audit_config(audio, config, settings, dict(kind="assembly", ref=ref), name)
    sources = dict(
        contract="episode-derived-recognition-sources/1",
        previous_audit_id=str(previous),
        part_audit_ids={str(position): str(audit_id) for position, audit_id in sorted(parts.items())},
    )
    if derive(audio, audit, composed, sources) != "candidates_generated":
        raise ContractError("episode_audio_derived_recognition_failed")
    return audit.audit_id
