"""Listener-facing schema descriptions, pinned independently of input projections."""

from podgen.domain.errors import ContractError

from .reader_descriptions import COMMENTARY_VERSION as COMMENTARY_VERSION
from .reader_descriptions import COMMISSION_VERSION as COMMISSION_VERSION
from .reader_descriptions import COMPACT_VERSION as COMPACT_VERSION
from .reader_descriptions import LISTENING_VERSION as LISTENING_VERSION
from .reader_descriptions import PRODUCTION_VERSION as PRODUCTION_VERSION
from .reader_descriptions import RECORDING_VERSION as RECORDING_VERSION
from .reader_descriptions import SCENE_COMPARISON_VERSION as SCENE_COMPARISON_VERSION
from .reader_descriptions import V1 as V1
from .reader_descriptions import V2 as V2
from .reader_descriptions import V3 as V3
from .reader_descriptions import V4 as V4
from .reader_descriptions import V5 as V5
from .reader_descriptions import VERSION as VERSION
from .reader_descriptions import describe_reader as describe_reader


def feedback_model(version):
    if version == "listener-experience/14":
        from .reading_audit.schemas import AuditedReader

        return AuditedReader
    from .roles import EditorialFeedback

    if version in (None, V1):
        return EditorialFeedback
    if version == V2:
        from .reader_feedback import ReaderFeedback

        return ReaderFeedback
    if version == V3:
        from podgen.writing.reading_audit.scopes import ReaderAssessment

        return ReaderAssessment
    if version in (
        V4,
        V5,
        VERSION,
        PRODUCTION_VERSION,
        COMMISSION_VERSION,
        RECORDING_VERSION,
        LISTENING_VERSION,
        COMMENTARY_VERSION,
        SCENE_COMPARISON_VERSION,
        COMPACT_VERSION,
    ):
        from podgen.writing.reading_audit.scopes import ReaderAssessmentV4

        return ReaderAssessmentV4
    raise ContractError("unknown_reader_review_schema_version")


def snapshot_model(value, *, revision_verification_contract=None):
    """A supplied snapshot selects its published shape; run output uses the manifest pin."""
    if "audit" in value:
        if revision_verification_contract not in (None, "editorial-recheck/3"):
            raise ContractError("reading_audit_snapshot_contract_mismatch")
        return feedback_model("listener-experience/14")
    if "assignment_results" in value:
        from .revision.verification import VERSION
        from .revision.verification import feedback_model as recheck_model

        return recheck_model(revision_verification_contract or VERSION)
    if "revision_scope" not in value:
        return feedback_model(V1)
    scope = value["revision_scope"]
    if isinstance(scope, dict) and "dependent_passages" in scope:
        return feedback_model(V3 if scope["scale"] == "sequence" and "sequence_ranges" not in scope else V4)
    return feedback_model(V2)
