import hashlib

from pydantic import ValidationError

from podgen.audio.fidelity.alignment import provenance
from podgen.audio.fidelity.candidates import VERSION_CANDIDATES, generate
from podgen.audio.fidelity.contracts import CandidateReportV7
from podgen.audio.fidelity.routing import rule_for
from podgen.audio.fidelity.tokens import VERSION as NORMALIZATION
from podgen.audio.media.recognition import clip
from podgen.audio.recognition.contracts import VERSION, Recognition
from podgen.audio.recognition.fish import parse
from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.audio.snapshots import schema_bytes

from .contracts import prefix

DERIVED = "audio-fidelity-derived-processing/1"


def from_receipt(row, receipt_ref):
    """A revision of this delivery's receipt, or a composed recognition that has no receipt."""
    prepared = row["prepared"]
    return prepared.get("contract") == DERIVED or prepared.get("source_receipt_ref") == receipt_ref


def revisions(journal, audit_id):
    values, number = [], 1
    root = prefix(audit_id) + ":processing:"
    with journal.read_operation():
        prepared = journal.get(root + "1")
        while prepared is not None:
            key = root + str(number)
            number += 1
            result, failure, following = journal.get_many(
                [key + ":result", key + ":failure", root + str(number)]
            )
            values.append(dict(key=key, prepared=prepared, result=result, failure=failure))
            prepared = following
    return values


def _schemas(journal, manifest):
    # Reprocessing can use a newer schema than the original recognition.
    schemas = {"recognition_schema_blob": Recognition, "candidates_schema_blob": CandidateReportV7}
    files = {field: schema_bytes(model) for field, model in schemas.items()}
    changed = {
        field: (body, media)
        for field, (body, media) in files.items()
        if manifest.get(field, {}).get("sha256") != hashlib.sha256(body).hexdigest()
        or manifest[field]["media_type"] != media
    }
    saved = dict(zip(changed, journal.blob_many(list(changed.values())), strict=True)) if changed else {}
    return {field: saved[field] if field in saved else manifest[field] for field in files}


def process(journal, config, manifest, delivery, previous, *, reason=None):
    key = prefix(config.audit_id)
    receipt_key = delivery["key"]
    output_key = f"{key}:processing:{len(previous) + 1}"
    routing = rule_for(config.recognition.language)
    journal.put(
        output_key,
        dict(
            contract="audio-fidelity-processing/1",
            source_receipt_ref=journal.ref(receipt_key + ":receipt").model_dump(mode="json"),
            parent_processing_ref=journal.ref(previous[-1]["key"]).model_dump(mode="json")
            if previous
            else None,
            reason=reason,
            recognition_contract=VERSION,
            candidates_contract=VERSION_CANDIDATES,
            review_routing=routing,
            normalization_contract=NORMALIZATION,
            alignment=provenance(config.recognition.language),
            **_schemas(journal, manifest),
        ),
    )
    try:
        receipt = delivery["receipt"]
        parsed = parse(journal.bytes(receipt_key + ":receipt", receipt["raw_response_blob"]))
        journal.put(
            output_key + ":recognition",
            dict(
                contract="audio-independent-recognition/1",
                output=parsed.model_dump(mode="json"),
                receipt_ref=journal.ref(receipt_key + ":receipt").model_dump(mode="json"),
                submitted_audio_ref=journal.ref(key + ":manifest").model_dump(mode="json"),
                submitted_audio_sha256=manifest["transport_proof"]["source_audio_sha256"],
                submitted_range=manifest["transport_proof"]["submitted_range"],
            ),
        )
        _publish(journal, config, manifest, output_key, parsed, routing)
        return "candidates_generated"
    except (ValueError, KeyError, TypeError, ValidationError, ContractError) as error:
        journal.put(
            output_key + ":failure",
            dict(
                contract="audio-fidelity-processing-failure/1",
                status="response_invalid",
                reason=str(error),
                receipt_ref=journal.ref(receipt_key + ":receipt").model_dump(mode="json"),
            ),
        )
        return "response_invalid"


def _publish(journal, config, manifest, output_key, parsed, routing):
    """Candidates and clips of one recognition of this subject."""
    key = prefix(config.audit_id)
    proof = manifest["transport_proof"]
    report = generate(
        config.audit_id,
        manifest["source"]["source"]["utterances"],
        parsed,
        proof["sample_rate_hz"],
        proof["sample_frames"],
        margin_seconds=config.clip_margin_seconds,
        max_clip_seconds=config.max_review_clip_seconds,
        review_routing=routing,
    )
    audio = None
    for candidate in report["candidates"]:
        if candidate["clip_status"] != "ready_for_extraction":
            continue
        if audio is None:
            audio = journal.bytes(key + ":manifest", manifest["audio_blob"])
        selected = candidate["audio_range"]
        body, extraction = clip(audio, selected["start_frame"], selected["end_frame"])
        candidate.update(
            clip_blob=journal.blob(body, "audio/wav"), extraction=extraction, clip_status="extracted"
        )
    CandidateReportV7.model_validate(report)
    journal.put(
        output_key + ":result",
        dict(
            contract="audio-fidelity-candidate-result/1",
            recognition_ref=journal.ref(output_key + ":recognition").model_dump(mode="json"),
            subject_manifest_ref=journal.ref(key + ":manifest").model_dump(mode="json"),
            report=report,
            checked_audio=dict(
                variant=manifest["audio_variant"],
                subject_ref=manifest.get("subject_ref", manifest.get("subject_result_ref")),
                subject_kind=manifest.get("subject_kind", "comparison_result"),
                audio_sha256=manifest["audio_blob"]["sha256"],
                decoded_ref=manifest["decoded_ref"],
                playback_audio_sha256=manifest["playback_audio_blob"]["sha256"],
                playback_normalization=manifest["playback_normalization"],
            ),
            audio_review_status="pending",
            production_ready=False,
        ),
    )


def derive(journal, config, composed, sources):
    """A recognition of a reassembled master composed from saved recognitions; nothing is sent.

    Unchanged parts keep the words and timings already recognized in the previous master,
    shifted to their new position; re-synthesized parts use their own new recognition.
    """
    from .prepare import prepare

    with journal.lock():
        manifest = prepare(journal, config)
        key = prefix(config.audit_id)
        previous = revisions(journal, config.audit_id)
        if any(row["result"] for row in previous):
            return "candidates_generated"
        output_key = f"{key}:processing:{len(previous) + 1}"
        routing = rule_for(config.recognition.language)
        journal.put(
            output_key,
            dict(
                contract=DERIVED,
                sources=sources,
                recognition_contract=VERSION,
                candidates_contract=VERSION_CANDIDATES,
                review_routing=routing,
                normalization_contract=NORMALIZATION,
                alignment=provenance(config.recognition.language),
                **_schemas(journal, manifest),
            ),
        )
        journal.put(
            output_key + ":recognition",
            dict(
                contract="audio-derived-recognition/1",
                output=composed.model_dump(mode="json"),
                sources=sources,
                submitted_audio_ref=journal.ref(key + ":manifest").model_dump(mode="json"),
                submitted_audio_sha256=manifest["transport_proof"]["source_audio_sha256"],
                submitted_range=manifest["transport_proof"]["submitted_range"],
            ),
        )
        _publish(journal, config, manifest, output_key, composed, routing)
        return "candidates_generated"
