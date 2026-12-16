"""Freeze the exact synthesis request, fence its dispatch and capture the raw response."""

from datetime import datetime, timezone

from podgen.audio.synthesis.contracts import HttpReceipt
from podgen.audio.synthesis.transport import encode_request
from podgen.domain.dispatch import publishing


def stamp():
    return datetime.now(timezone.utc).isoformat()


def prefix(cell_id, take):
    return f"sample:{cell_id}:take:{take}"


def _record_wire(journal, key, value, field, body, media):
    def attach(refs):
        return {key: {**value, field: refs[0]}}

    return journal.put_media([(body, media)], attach)[key]


def prepare_attempt(journal, cell, profile, request, previous, retake_reason):
    take = previous[-1]["take"] + 1 if previous else 1
    key = prefix(cell["cell_id"], take)
    prepared = dict(
        contract="audio-attempt/1",
        cell_id=cell["cell_id"],
        take=take,
        request=cell["request"],
        source_ref=cell["source_ref"],
        profile=profile.model_dump(mode="json"),
        reservation_usd=profile.reservation_usd,
        attempt_kind="artistic_retake" if retake_reason else "original",
        reason=retake_reason,
        parent_attempt_ref=journal.ref(previous[-1]["key"] + ":prepared").model_dump(mode="json")
        if previous
        else None,
    )
    prepared = _record_wire(
        journal,
        key + ":prepared",
        prepared,
        "wire_request_blob",
        encode_request(request),
        "application/json",
    )
    return dict(
        take=take,
        key=key,
        prepared=prepared,
        intent=None,
        receipt=None,
        audio=None,
        budget=None,
        result=None,
        failure=None,
        processing=[dict(key=key, prepared=None, result=None, failure=None, decoded=None)],
        processing_key=key,
    )


def submit(journal, row, request, transport, credential):
    key = row["key"]
    intent = dict(
        contract="audio-submit-intent/1",
        prepared_ref=journal.ref(key + ":prepared").model_dump(mode="json"),
        submitted_at=stamp(),
    )
    with publishing("audio_submit", f"{journal.run_id}:{row['prepared']['cell_id']}:{row['take']}"):
        journal.put(key + ":submit", intent)
    row["intent"] = intent
    response = transport.submit(request, credential)
    receipt = dict(
        contract="audio-http-receipt/1",
        prepared_ref=journal.ref(key + ":prepared").model_dump(mode="json"),
        status_code=response.status_code,
        headers=response.headers,
        elapsed_ms=response.elapsed_ms,
        complete=response.complete,
        error=response.error,
        received_at=stamp(),
    )
    receipt = _record_wire(
        journal,
        key + ":receipt",
        receipt,
        "raw_response_blob",
        response.body,
        response.headers.get("content-type", "application/octet-stream"),
    )
    row["receipt"] = receipt
    return response


def replay(journal, row):
    key, receipt = row["key"], row["receipt"]
    return HttpReceipt(
        receipt["status_code"],
        receipt["headers"],
        journal.bytes(key + ":receipt", receipt["raw_response_blob"]),
        receipt["elapsed_ms"],
        receipt["complete"],
        receipt["error"],
    )
