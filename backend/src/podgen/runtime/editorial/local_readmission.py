"""Re-evaluate a saved reading locally without a new provider request."""

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.persistence.private_journal.attempt_projection import stage_for_attempt
from podgen.runtime.models.response_content import output_text
from podgen.writing.reading_audit.consistency import (
    ADMISSIBILITY_VERSION,
    DELTA_VERSION,
    EVIDENCE_VERSION,
    KEY,
    RETAINED_EVIDENCE_VERSION,
)

from .contracts import RunFailure
from .reading_workflow import is_reading
from .rejected_output import saved_text
from .retry import prepare_retry
from .validation import load_unique_json

KIND = "local_readmission"
AUTHORIZATION = "local-readmission/2"
# A rejection is readmissible only under the successor contract that owns its repair.
SUCCESSORS = {
    ("audit_retained_evidence_missing", ADMISSIBILITY_VERSION): RETAINED_EVIDENCE_VERSION,
    ("audit_verdict_evidence_missing", DELTA_VERSION): EVIDENCE_VERSION,
}
ACCESS_REFUSAL = "reference_unavailable"


def readmissible_access_refusal(row):
    return (
        row["status"] == "validation_failed"
        and is_reading(row["stage"])
        and row.get("failure_code") == ACCESS_REFUSAL
        and row["attempt_kind"] != KIND
    )


def _admission(journal, target):
    def refuse():
        raise RunFailure(
            "local_readmission_not_eligible", run_id=target["run_id"], invocation_id=target["invocation_id"]
        )

    if (
        not is_reading(target["stage"])
        or target["status"] != "validation_failed"
        or target["attempt_kind"] == KIND
        or target["operation_kind"] not in ("role", "anchor_repair")
    ):
        refuse()
    code = target.get("failure_code")
    manifest = journal.manifest(target["run_id"])
    if target["stage"] not in manifest["stages"]:
        refuse()
    pinned = manifest.get(KEY)
    # An access refusal of saved evidence is checked again under the same contract: fresh access decides.
    successor = SUCCESSORS.get((code, pinned)) or (pinned if code == ACCESS_REFUSAL and pinned else None)
    if successor is None:
        refuse()
    text, request, ref = saved_text(journal, target, code="local_readmission_not_eligible")
    if code == "audit_verdict_evidence_missing":
        from podgen.writing.reading_audit.uncited import eligible

        if target["stage"] != "fact-review" or not eligible(load_unique_json(text)):
            refuse()
    return dict(
        kind=AUTHORIZATION,
        target_invocation_id=str(target["invocation_id"]),
        failure_code=code,
        admission_contract=successor,
        response_ref=ref.model_dump(mode="json"),
        web_search=any(t.get("type") == "web_search" for t in request.get("tools", [])),
    )


def authorize(journal, command, target_id, *, guard, allow_create=True):
    with journal.read_operation():
        stage = stage_for_attempt(journal, command.run_id, target_id)
        rows = journal.attempts(command.run_id, stage) if stage else ()
        target = next((row for row in rows if row["invocation_id"] == target_id), None)
        if target is None:
            raise RunFailure("local_readmission_not_eligible", run_id=command.run_id)
        child = next(
            (row for row in rows if row["attempt_kind"] == KIND and row["parent_invocation_id"] == target_id),
            None,
        )
        if child is not None:
            return child
        if not allow_create or rows[-1]["invocation_id"] != target_id:
            raise RunFailure("local_readmission_not_current", run_id=command.run_id, invocation_id=target_id)
        admission = _admission(journal, target)
    guard()
    return prepare_retry(journal, target, target, KIND, **admission)


def saved_output(journal, invocation):
    if invocation["status"] != "prepared":
        raise RunFailure(
            "local_readmission_action_used",
            run_id=invocation["run_id"],
            invocation_id=invocation["invocation_id"],
        )
    grant = journal.request_record(invocation)["authorization"]
    ref = RuntimeRef.model_validate(grant["response_ref"])
    blob = BlobRef.model_validate(journal.read(ref)["response_blob"])
    return output_text(load_unique_json(journal.read_blob(ref, blob)), web_search=grant["web_search"])


def admission_policy(journal, invocation, pinned):
    if invocation["attempt_kind"] != KIND:
        return pinned, False
    return journal.request_record(invocation)["authorization"]["admission_contract"], True
