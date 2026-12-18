"""Fact findings cite the compact support needed by a subsequent writer."""

from podgen.domain.errors import ContractError

from .fact_feedback import FactFeedback as FactFeedback
from .fact_feedback import FactFinding as FactFinding
from .fact_feedback import SourcedFactFinding as SourcedFactFinding

VERSION = "fact-revision/5"


def feedback_model(version=VERSION):
    if version != VERSION:
        raise ContractError("unknown_fact_review_schema_version")
    from .reading_audit.schemas import AuditedFact

    return AuditedFact


def snapshot_model(value):
    if "audit" not in value:
        raise ContractError("reading_audit_snapshot_contract_mismatch")
    return feedback_model()
