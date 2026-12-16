"""Validate the immutable research request and record its approval under the run lock."""

from datetime import datetime, timezone

from podgen.domain.canonical import canonical_bytes, digest
from podgen.domain.errors import Conflict, ContractError

from .contracts import Approval, is_line_request


class MissingManifest(ContractError):
    def __init__(self):
        super().__init__("hosted_research_manifest_missing_or_changed")


class LineResearchRequired(ContractError):
    def __init__(self):
        super().__init__("episode_line_research_runner_missing")


def now():
    return datetime.now(timezone.utc).isoformat()


def checked_request(value):
    if value is None:
        raise MissingManifest()
    if not value or digest(value["request"]) != value["request_hash"]:
        raise ContractError("hosted_research_manifest_missing_or_changed")
    return value


def _read_manifest(journal, records):
    value = checked_request(records.get("manifest"))
    if journal.bytes("manifest", value["request_blob"]) != canonical_bytes(value["request"]):
        raise ContractError("hosted_research_request_bytes_changed")
    return value


def manifest(journal):
    with journal.read_operation():
        return _read_manifest(journal, journal.get_many(("manifest",)))


def _commission(journal):
    with journal.read_operation():
        records = journal.get_many(("manifest", "approval"))
        value = _read_manifest(journal, records)
        # Remote storage releases the original snapshot. Recheck the approval
        # alongside the returned request before using or returning either.
        if "approval" in records:
            journal.authorize("approval")
        return value, records.get("approval")


def verify(value, approval):
    if approval.request_hash != value["request_hash"]:
        raise ContractError("hosted_research_approval_request_mismatch")


def _save(journal, approval):
    saved = dict(
        approval=approval.model_dump(mode="json"),
        actor_id=str(journal.repo.actor_id),
        approved_at=now(),
        manifest_ref=journal.ref("manifest").model_dump(mode="json"),
    )
    journal.put("approval", saved)
    return saved


def approve(journal, approval):
    with journal.lock():
        value, saved = _commission(journal)
        verify(value, approval)
        if saved:
            if saved["approval"] != approval.model_dump(mode="json"):
                raise Conflict("hosted_research_approval_changed")
            return saved
        return _save(journal, approval)


def authorized(journal, approval_if_missing=None, *, hosted_only=False):
    """The caller holds the run lock until the provider exchange is journalled."""
    value, saved = _commission(journal)
    if hosted_only and is_line_request(value["request"]):
        raise LineResearchRequired()
    if saved:
        verify(value, Approval.model_validate(saved["approval"]))
    else:
        if approval_if_missing is None:
            raise ContractError("hosted_research_requires_approval")
        approval = approval_if_missing(value["request_hash"])
        verify(value, approval)
        _save(journal, approval)
    return value
