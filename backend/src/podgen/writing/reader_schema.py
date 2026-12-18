"""The listener reading form: the audited reader of reading-audit."""

from podgen.domain.errors import ContractError

VERSION = "listener-experience/14"


def feedback_model(version=VERSION):
    if version != VERSION:
        raise ContractError("unknown_reader_review_schema_version")
    from .reading_audit.schemas import AuditedReader

    return AuditedReader


def snapshot_model(value, *, revision_verification_contract=None):
    """A supplied reading must have the audited form."""
    if "audit" not in value or revision_verification_contract not in (None, "editorial-recheck/3"):
        raise ContractError("reading_audit_snapshot_contract_mismatch")
    return feedback_model()
