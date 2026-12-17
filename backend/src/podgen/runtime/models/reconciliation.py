"""Read a known generation before admitting a replacement; never submit from this module."""

from podgen.domain.dispatch import before_external
from podgen.domain.errors import RunFailure
from podgen.runtime.models.reader_transport import temporary_background

from .contracts import ProviderFault
from .response_content import decode_response


def retrieve(gateway, invocation, profile, *, guard):
    identity = invocation.get("provider_response_id")
    journal = gateway.journal
    raw = journal.last_response(invocation)
    if not identity and raw is None:
        return None
    body = journal.request(invocation)
    value, error = decode_response(raw, body, identity)
    saved = value.get("status") == "completed" and not (error and temporary_background(body))
    if not saved and not identity:
        return None
    guard()
    if saved:
        if error:
            raise RunFailure(error, run_id=invocation["run_id"], invocation_id=invocation["invocation_id"])
        usage = value.get("usage") or {}
        if "turn_index" in invocation:
            return journal.transition(
                invocation,
                "response_completed",
                provider_id=value["id"],
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
            )
        gateway._output_text(invocation, value)
        return dict(
            invocation,
            provider_response_id=value["id"],
            **{k: usage[k] for k in ("input_tokens", "output_tokens") if usage.get(k) is not None},
        )
    provider = gateway.provider_factory(profile)
    try:
        before_external("model_retrieve", str(invocation["invocation_id"]))
        guard()
        reply = provider.retrieve(identity)
    except ProviderFault as fault:
        journal.event(invocation, "reconciliation_error", reply=fault.reply, data=dict(code=fault.code))
        if fault.code in ("provider_http_404", "provider_http_410", "response_not_retrievable"):
            return None
        raise RunFailure(
            fault.code, run_id=invocation["run_id"], invocation_id=invocation["invocation_id"]
        ) from None
    receipt = gateway._archive_reply(invocation, reply, body, reconciled=True)
    response, completed = gateway._receive(receipt, profile, body, provider, guard, reconciled=True)
    if "turn_index" not in invocation:
        gateway._output_text(completed, response)
    return completed
