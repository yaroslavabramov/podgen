"""Resolve exact versions from the bounded plan-review journal."""

from uuid import UUID, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.writing.plan_editing import BLIND, CANDIDATES, DIRECT, JUDGMENT, ORDINARY, POLISH
from podgen.writing.plan_editing import VERSION as PLAN_EDITING_VERSION
from podgen.writing.plan_editing.readings import combine, direct


def decision_ref(ordinary_ref):
    return RuntimeRef(
        record_kind="tool_execution",
        record_id=uuid5(UUID(str(ordinary_ref["record_id"])), PLAN_EDITING_VERSION),
    )


def latest_candidate(journal, run_id, stages):
    names = [s for s in CANDIDATES if s in stages]
    attempts = journal.attempts_many(run_id, names)
    for stage in reversed(names):
        if rows := attempts[stage]:
            row = rows[-1]
            if row["status"] == "completed":
                record = journal.output(row)
                if stage != POLISH or record["output"].get("complete") is not False:
                    return row, record
    return None, None


def effective(journal, ordinary, ref):
    combined_ref = decision_ref(ref.model_dump(mode="json"))
    combined = journal.read(combined_ref)
    if (
        combined["ordinary_ref"] != ref.model_dump(mode="json")
        or combined["ordinary"] != ordinary["output"]
        or combined["candidate_plan_ref"] != ordinary["candidate_plan_ref"]
        or combined["candidate_plan_hash"] != ordinary["candidate_plan_hash"]
    ):
        raise ContractError("plan_editorial_decision_binding_mismatch")
    return combined_ref, combined


def verify_approval(journal, decision, ref):
    refs = [decision[k] for k in ("ordinary_ref", "independent_ref", "judgment_ref") if decision[k]]
    if not decision["independent_ref"] or ref != decision_ref(decision["ordinary_ref"]).model_dump(
        mode="json"
    ):
        raise ContractError("plan_editorial_approval_missing")
    records = journal.read_many([RuntimeRef.model_validate(r) for r in refs])
    if any(
        any(record[key] != decision[key] for key in ("run_id", "candidate_plan_hash", "candidate_plan_ref"))
        for record in records
    ):
        raise ContractError("plan_editorial_approval_candidate_mismatch")
    ordinary, blind, *judgments = records
    index = ORDINARY.index(decision["stage"])
    previous_ref = decision["previous_review_ref"]
    if (
        ordinary["stage"] != ORDINARY[index]
        or blind["stage"] != BLIND[index]
        or (ordinary["review_dependencies"]["previous_review"] != previous_ref)
    ):
        raise ContractError("plan_editorial_reading_binding_mismatch")
    if decision["contract"] == DIRECT:
        if judgments or decision["judgment_ref"]:
            raise ContractError("plan_editorial_direct_policy_has_no_judgment")
        qualified = direct(blind["output"], final=index == len(ORDINARY) - 1)
    elif judgments:
        (judgment,) = judgments
        if judgment["stage"] != JUDGMENT[index] or judgment["review_dependencies"] != {
            "independent_reading": decision["independent_ref"],
            "previous_review": decision["previous_review_ref"],
        }:
            raise ContractError("plan_editorial_judgment_binding_mismatch")
        qualified = judgment["output"]
    elif blind["output"]["findings"]:
        raise ContractError("plan_editorial_judgment_missing")
    else:
        if previous_ref:
            previous = journal.read(RuntimeRef.model_validate(previous_ref))
            if any(row["reading"] == "qualifications" for row in previous["assignments"]):
                raise ContractError("plan_editorial_assignment_verification_missing")
        qualified = {"decision": "accept", "findings": []}
    output, tasks = combine(ordinary["output"], qualified)
    if (
        output != decision["output"]
        or tasks != decision["assignments"]
        or ordinary["output"] != decision["ordinary"]
        or qualified != decision["qualifications"]
    ):
        raise ContractError("plan_editorial_approval_changed")
