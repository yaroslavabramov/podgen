"""Persist and validate the evidence of plan acceptance independently of plan generation."""

from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError

from .contracts import RunFailure


def has_blocking_requests(output):
    return any(item["blocking"] for item in output.get("research_requests", []))


def clearance_ref(run_id):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, "planning-clearance"))


def record(journal, command, records, candidate, candidate_ref, review, review_ref):
    if has_blocking_requests(review) or review["decision"] == "needs_research":
        raise RunFailure("planning_needs_research", run_id=command.run_id)
    if review["decision"] != "accept":
        raise RunFailure("planning_revision_limit_exhausted", run_id=command.run_id)
    proof = dict(
        contract="writing-planning-clearance-v1",
        run_id=str(command.run_id),
        candidate_plan_ref=candidate_ref,
        candidate_plan_hash=digest(candidate),
        plan_review_ref=review_ref,
        executed_stages=list(records),
        decision="accept",
        semantic_acceptance=False,
        production_ready=False,
    )
    if command.plan_editorial_policy:
        proof["plan_editorial_policy"] = command.plan_editorial_policy
    attempts = journal.attempts_many(command.run_id, list(records))
    target_repairs = [
        row for rows in attempts.values() for row in rows if row["attempt_kind"] == "plan_target_repair"
    ]
    if target_repairs:
        proof["additional_conditions"] = [
            dict(kind="plan-target-repair-v1", invocation_id=str(row["invocation_id"]), stage=row["stage"])
            for row in target_repairs
        ]
    journal.record(proof, record_id=clearance_ref(command.run_id).record_id)
    return proof


def verify_clearance(journal, run_id):
    return clearance_records(journal, run_id)[0]


def clearance_records(journal, run_id):
    proof = journal.read(clearance_ref(run_id))
    candidate, review = journal.read_many(
        [
            RuntimeRef.model_validate(proof["candidate_plan_ref"]),
            RuntimeRef.model_validate(proof["plan_review_ref"]),
        ]
    )
    if policy := proof.get("plan_editorial_policy"):
        from podgen.runtime.evaluation.plan_decisions import verify_approval
        from podgen.writing.plan_editing import VERSIONS

        if policy not in VERSIONS or review["contract"] != policy:
            raise ContractError("invalid_planning_clearance")
        verify_approval(journal, review, proof["plan_review_ref"])

    if (
        proof["run_id"] != str(run_id)
        or proof["decision"] != "accept"
        or candidate["run_id"] != str(run_id)
        or review["run_id"] != str(run_id)
        or review["candidate_plan_ref"] != proof["candidate_plan_ref"]
        or review["candidate_plan_hash"] != proof["candidate_plan_hash"]
        or digest(candidate["output"]) != proof["candidate_plan_hash"]
        or review["output"]["decision"] != "accept"
        or has_blocking_requests(candidate["output"])
        or has_blocking_requests(review["output"])
    ):
        raise ContractError("invalid_planning_clearance")
    return proof, candidate, review
