from datetime import datetime, timezone

from podgen.domain.dispatch import publishing
from podgen.domain.errors import Conflict

from .budget import INTENT
from .contracts import FidelityConfigV3, prefix


def submit(
    journal, config, manifest, delivery, submitted, policy, reservation, credential, transport, *, wire
):
    root = prefix(config.audit_id)
    key = delivery["key"]
    claim_key = "recognition-subject:" + str(config.subject_ref.record_id)
    claim = dict(audit_manifest_ref=journal.ref(root + ":manifest").model_dump(mode="json"))
    if journal.get(claim_key) not in (None, claim):
        raise Conflict("recognition_subject_already_requested_use_original_audit")
    intent = dict(
        contract=INTENT,
        manifest_ref=claim["audit_manifest_ref"],
        submitted_at=datetime.now(timezone.utc).isoformat(),
        reservation_usd=reservation,
        request_number=submitted + 1,
        max_requests=policy["max_total_requests"],
        max_cost_usd=policy["max_total_cost_usd"],
        retry_authorization_ref=journal.ref(key + ":authorization").model_dump(mode="json")
        if delivery["authorization"]
        else None,
    )
    if isinstance(config, FidelityConfigV3):
        intent["delivery_budget_ref"] = config.delivery_budget_ref.model_dump(mode="json")
    if wire is None:
        wire = journal.bytes(root + ":manifest", manifest["wire_blob"])
    with publishing("audio_recognition", f"{journal.run_id}:{key}"):
        journal.put_intent(key + ":submit", intent, preceding={claim_key: claim})
    response = transport.submit(manifest["request"], wire, credential)
    name = key + ":receipt"
    media = response.headers.get("content-type", "application/octet-stream")
    saved = journal.put_media(
        [(response.body, media)],
        lambda refs: {
            name: dict(
                contract="audio-recognition-http-receipt/1",
                submit_ref=journal.ref(key + ":submit").model_dump(mode="json"),
                status_code=response.status_code,
                headers=response.headers,
                raw_response_blob=refs[0],
                elapsed_ms=response.elapsed_ms,
                complete=response.complete,
                error=response.error,
            )
        },
    )
    return dict(delivery, intent=intent, receipt=saved[name], body=response.body)
