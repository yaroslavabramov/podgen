"""The listener reading form: the audited reader."""

from podgen.domain.errors import ContractError

VERSION = "listener-experience/14"


def feedback_model():
    from .reading_audit.schemas import AuditedReader

    return AuditedReader


def snapshot_model(value):
    """A supplied reading must have the audited form."""
    if "audit" not in value:
        raise ContractError("reading_audit_snapshot_contract_mismatch")
    return feedback_model()
