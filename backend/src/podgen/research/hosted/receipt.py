"""Lossless HTTP receipts, including exchanges with no response bytes."""

from itertools import batched

from podgen.domain.errors import ContractError

from .commission import now

BLOB_RECEIPT = "hosted-research-http/1"
EMPTY_RECEIPT = "hosted-research-http/2"


def metadata(journal, key, response):
    """Immutable envelope. The journal binds the exact bytes in the receipt transaction."""
    # Zero bytes carry no content and need no shared storage identity.
    return dict(
        contract=BLOB_RECEIPT if response.body else EMPTY_RECEIPT,
        status_code=response.status_code,
        headers=response.headers,
        complete=response.complete,
        error=response.error,
        raw_response_blob=None,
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


def exchanges(journal, keys):
    """Pair intent and receipt in one bounded read. Missing receipts remain visible."""
    for group in batched(keys, 32):
        saved = journal.get_many([key + suffix for key in group for suffix in (":intent", ":receipt")])
        for key in group:
            yield key, saved.get(key + ":intent"), saved.get(key + ":receipt")
