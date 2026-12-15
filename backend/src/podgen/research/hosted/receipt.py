"""Lossless HTTP receipts, including exchanges with no response bytes."""

from podgen.domain.errors import ContractError

from .commission import now

BLOB_RECEIPT = "hosted-research-http/1"
EMPTY_RECEIPT = "hosted-research-http/2"


def capture(journal, key, response):
    # Zero bytes carry no content and need no shared storage identity.
    return dict(
        contract=BLOB_RECEIPT if response.body else EMPTY_RECEIPT,
        status_code=response.status_code,
        headers=response.headers,
        complete=response.complete,
        error=response.error,
        raw_response_blob=journal.blob(response.body) if response.body else None,
        received_at=now(),
        intent_ref=journal.ref(key + ":intent").model_dump(mode="json"),
    )


def read_body(journal, key, receipt):
    """Decode the body of a receipt already authorized by the journal."""
    blob = receipt["raw_response_blob"]
    if receipt["contract"] == EMPTY_RECEIPT and blob is None:
        return b""
    if receipt["contract"] != BLOB_RECEIPT or blob is None:
        raise ContractError("hosted_research_invalid_receipt_body")
    return journal.bytes(key + ":receipt", blob)
