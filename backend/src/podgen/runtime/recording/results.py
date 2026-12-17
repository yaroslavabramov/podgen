"""Decode saved responses; media failures are distinct from uncertain archive publication."""

from podgen.audio.media.processing import VERSION, decode, normalize, tools
from podgen.audio.synthesis.registry import adapter
from podgen.domain.errors import ContractError

from .costs import estimate
from .descriptors import ProcessingResult

ASSEMBLY_INPUT = "ffmpeg-assembly-input/1"
MEDIA_ERRORS = (ContractError, ValueError, KeyError, TypeError)


def processing_contract(config):
    return getattr(config, "processing_contract", VERSION)


def process(journal, key, profile, config, request, response, **options):
    return process_result(journal, key, profile, config, request, response, **options).status


def process_result(
    journal,
    key,
    profile,
    config,
    request,
    response,
    *,
    output_key=None,
    reason=None,
    attempt=None,
    processing=None,
):
    output_key = output_key or key
    attempt = attempt if attempt is not None else journal.get(key + ":prepared")
    processing = processing or dict(
        contract="audio-processing-attempt/1",
        processing_contract=processing_contract(config),
        tool_versions=tools(),
        source_receipt_ref=journal.ref(key + ":receipt").model_dump(mode="json"),
        reason=reason,
    )
    receipt_ref = journal.ref(key + ":receipt").model_dump(mode="json")
    try:
        audio = adapter(profile.synthesis.provider).decode(request, response)
    except MEDIA_ERRORS as error:
        failure = _failure(receipt_ref, "provider_decode", error)
        journal.put_many({output_key + ":processing": processing, output_key + ":failure": failure})
        return ProcessingResult(failure["status"], output_key, processing, failure=failure)

    # Supplier usage must survive a process exit inside the local codec.
    provider = _provider_output(journal, key, output_key, processing, audio, receipt_ref)
    try:
        pcm, metrics = decode(audio)
    except MEDIA_ERRORS as error:
        failure = _failure(receipt_ref, "media_processing", error)
        journal.put(output_key + ":failure", failure)
        return ProcessingResult(failure["status"], output_key, processing, provider, failure=failure)

    values = [(pcm, "audio/wav")]
    failure = None
    try:
        listening, normalized = _playback(pcm, metrics, config)
    except MEDIA_ERRORS as error:
        failure = _failure(receipt_ref, "media_processing", error)
    else:
        if listening is not None:
            values.append((listening, "audio/wav"))

    def build(blobs):
        records = {
            output_key + ":decoded": dict(
                contract="audio-decoded-output/1",
                pcm_blob=blobs[0],
                metrics=metrics,
                provider_output_ref=journal.ref(key + ":audio").model_dump(mode="json"),
            )
        }
        if failure is not None:
            records[output_key + ":failure"] = failure
        else:
            records[output_key + ":result"] = dict(
                contract="audio-sample-result/1",
                cell_id=attempt["cell_id"],
                take=attempt["take"],
                provider_audio_blob=provider["provider_audio_blob"],
                decoded_pcm_blob=blobs[0],
                blind_audio_blob=blobs[-1],
                metrics=metrics,
                normalization=normalized,
                cost=_cost(profile, audio, response),
                receipt_ref=receipt_ref,
                decoded_ref=journal.ref(output_key + ":decoded").model_dump(mode="json"),
                production_ready=False,
            )
        return records

    # Lost publication acknowledgements must invalidate the operation ledger.
    records = journal.put_media(values, build)
    return ProcessingResult(
        failure["status"] if failure else "completed",
        output_key,
        processing,
        provider,
        records.get(output_key + ":decoded"),
        records.get(output_key + ":result"),
        failure,
    )


def _provider_output(journal, key, output_key, processing, audio, receipt_ref):
    def build(blobs):
        return {
            output_key + ":processing": processing,
            key + ":audio": dict(
                contract="audio-provider-output/1",
                provider_audio_blob=blobs[0],
                encoding=audio.encoding,
                sample_rate_hz=audio.sample_rate_hz,
                request_id=audio.request_id,
                usage=audio.usage,
                usage_basis=audio.usage_basis,
                alignment=audio.alignment,
                receipt_ref=receipt_ref,
            ),
        }

    return journal.put_media([(audio.audio, audio.media_type)], build)[key + ":audio"]


def _cost(profile, audio, response):
    return dict(
        estimate(profile, audio.usage, audio.usage_basis),
        provider_reported_headers={
            k: v
            for k, v in response.headers.items()
            if k in ("character-cost", "x-character-count", "x-characters-used")
        },
    )


def _playback(pcm, metrics, config):
    if processing_contract(config) == ASSEMBLY_INPUT:
        return None, dict(
            contract=ASSEMBLY_INPUT,
            normalization_type="none",
            applied_gain_db=0,
            integrated_lufs=metrics["integrated_lufs"],
            true_peak_dbtp=metrics["true_peak_dbtp"],
            sample_rate_hz=metrics["sample_rate_hz"],
            channels=metrics["channels"],
            codec="pcm_s32le",
        )
    return normalize(pcm, config.loudness_lufs, config.true_peak_dbtp)


def _failure(receipt_ref, phase, error):
    return dict(
        contract="audio-failure/1",
        status="processing_failed" if phase == "media_processing" else "response_invalid",
        phase=phase,
        reason=str(error),
        receipt_ref=receipt_ref,
    )
