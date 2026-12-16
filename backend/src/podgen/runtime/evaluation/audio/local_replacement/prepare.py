"""Validate every target against one master before saving proposals or requesting speech."""

from itertools import batched

from podgen.audio.media.processing import tools
from podgen.audio.media.recognition import clip
from podgen.audio.synthesis.registry import adapter
from podgen.audio.synthesis.transport import encode_request
from podgen.domain.canonical import canonical_bytes, digest
from podgen.domain.errors import Conflict, ContractError

from ..contracts import VoiceCandidate
from .context import compile_context
from .contracts import ProposalConfigV2, prefix
from .master import load


def prepare(journal, config):
    return prepare_batch(journal, [config])[0]


def prepare_batch(journal, configs, *, reuse_proposal_reason=False):
    """The caller owns the comparison lock. Keep one master and one clip pair in memory."""
    if not configs or len({c.proposal_id for c in configs}) != len(configs):
        raise ContractError("local_replacement_apply_requires_unique_proposals")
    if any(c.comparison_run_id != journal.run_id for c in configs):
        raise ContractError("local_replacement_wrong_run")
    first = configs[0]
    if any(
        c.parent_subject != first.parent_subject or c.recognition_audit_id != first.recognition_audit_id
        for c in configs
    ):
        raise ContractError("local_replacement_batch_requires_same_exact_parent_and_timeline")

    keys = [prefix(c.proposal_id) + ":proposal" for c in configs]
    saved = [row for group in batched(keys, 64) for row in journal.get_many(group)]
    fresh = {}
    for i, (config, existing) in enumerate(zip(configs, saved, strict=True)):
        if existing:
            expected = config.model_dump(mode="json")
            if reuse_proposal_reason:
                # A later confirmation has its own reason. Keep the original
                # proposal immutable and check every other field as usual.
                expected["reason"] = existing["payload"]["configuration"]["reason"]
            if existing["payload"]["configuration_hash"] != digest(expected):
                raise Conflict("local_replacement_proposal_changed_create_revision")
            continue
        if not isinstance(config, ProposalConfigV2):
            raise ContractError("local_replacement_legacy_prepare_requires_contextual_revision")
        if config.parent_proposal_ref:
            previous = journal.base.read(config.parent_proposal_ref)
            old_id = previous["payload"]["configuration"]["proposal_id"]
            if journal.ref(prefix(old_id) + ":proposal") != config.parent_proposal_ref:
                raise ContractError("local_replacement_invalid_proposal_parent")
        fresh[i] = config
    if not fresh and len(saved) == 1:
        return saved

    drafts = {}
    if fresh:
        master = load(journal, first)
        versions = tools()
        drafts = {i: _draft(master, config, versions) for i, config in fresh.items()}
    frames = [
        (record["payload"] if record else drafts[i][0])["frame_range"] for i, record in enumerate(saved)
    ]
    spans = sorted((f["start_frame"], f["end_frame"]) for f in frames)
    if any(right[0] < left[1] for left, right in zip(spans, spans[1:], strict=False)):
        raise ContractError("local_replacement_splice_overlap_or_format_mismatch")

    bindings = [r["payload"]["timeline_blob"] for r in saved if r]
    if fresh:
        timeline = journal.blob(canonical_bytes(master.timeline), "application/json")
        bindings.append(timeline)
    if any(binding != bindings[0] for binding in bindings[1:]):
        raise ContractError("local_replacement_batch_requires_same_exact_parent_and_timeline")
    for i, (payload, wire) in drafts.items():
        saved[i] = _publish(journal, keys[i], master, timeline, payload, wire)
    return saved


def _draft(master, config, versions):
    finding, units = master.selection(config)
    params, frames, parent = master.params, master.frames, master.parent
    raw = config.model_dump(mode="json")
    selectors = [item for unit in units for item in unit["script_ranges"]]
    if len(selectors) > 2:
        raise ContractError("local_replacement_selection_exceeds_two_sentences")
    start, end = units[0]["start_frame"], units[-1]["end_frame"]
    if not 0 <= start < end <= frames:
        raise ContractError("local_replacement_invalid_frame_range")
    profile = VoiceCandidate.model_validate(parent["profile"])
    source = parent["source"]["source"]
    if profile.synthesis.output_language != config.localization.recognition.language:
        raise ContractError("local_replacement_output_language_unsupported_by_localization")
    short, context_selection = compile_context(
        config.proposal_id, source, selectors, profile.synthesis.output_language
    )
    request = adapter(profile.synthesis.provider).prepare(profile.synthesis, short)
    value = dict(
        contract="audio-local-replacement-draft/2",
        configuration=raw,
        configuration_hash=digest(raw),
        parent_subject=config.parent_subject.model_dump(mode="json"),
        parent_audio_sha256=parent["audio_blob"]["sha256"],
        parent_audio_blob=parent["audio_blob"],
        source_ref=parent["source_ref"],
        source_script_ref=parent["source"]["source_script_ref"],
        source_script_hash=parent["source"]["source_script_hash"],
        error_source="human",
        human_reason=config.reason,
        recognition_origin=master.origin,
        frame_range=dict(
            start_frame=start, end_frame=end, sample_rate_hz=params[2], sample_width_bytes=params[1]
        ),
        script_ranges=selectors,
        selected_units=units,
        text="\n".join(item["text"] for item in selectors),
        profile=parent["profile"],
        synthesis_input=short.model_dump(mode="json"),
        request=request.model_dump(mode="json"),
        parent_normalization=parent["playback_normalization"],
        render_policy="source_global_gain_capped_to_parent_true_peak_no_fades",
        boundary_precision="recognizer_hypothesis_or_exact_prior_replacement_group",
        tool_versions=versions,
        production_ready=False,
    )
    if finding is not None:
        value["finding"] = finding
    value["context_selection"] = context_selection
    value["localization"] = config.localization.model_dump(mode="json")
    return value, encode_request(request)


def _publish(journal, key, master, timeline, value, wire):
    frames = value["frame_range"]
    start, end = frames["start_frame"], frames["end_frame"]
    context = round(value["configuration"]["context_seconds"] * frames["sample_rate_hz"])
    preview, extraction = clip(master.audio, max(0, start - context), min(master.frames, end + context))
    selected, selected_extraction = clip(master.audio, start, end)
    request, context_audio, selected_audio = journal.blob_many(
        [(wire, "application/json"), (preview, "audio/wav"), (selected, "audio/wav")]
    )
    value.update(
        wire_blob=request,
        timeline_blob=timeline,
        context_audio_blob=context_audio,
        context_extraction=extraction,
        selected_audio_blob=selected_audio,
        selected_extraction=selected_extraction,
    )
    proposal = dict(
        contract="audio-local-replacement-proposal-record/1", proposal_hash=digest(value), payload=value
    )
    journal.put(key, proposal)
    return proposal
