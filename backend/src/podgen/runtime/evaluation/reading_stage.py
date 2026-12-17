"""One immutable reading/rewrite invocation, bound to the exact full script and source readings."""

from dataclasses import dataclass

from pydantic import ValidationError

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.evaluation import author_material, local_readmission

from .contracts import RunFailure
from .journal_completion import StageCompletion
from .reading_commission import ReadingInput, prepare
from .reading_history import Revision
from .reading_response import record_output, verify_record
from .review_repair import prepare_anchor_repair
from .stage import StageResult
from .usage import prior_attempt_usage


@dataclass(frozen=True)
class ReadingResult(StageResult):
    revision: Revision | None = None


def execute_reading_stage(
    stage,
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    totals,
    guard,
    script,
    script_ref,
    readings=None,
    reading_refs=None,
    decision=None,
    approved_plan=None,
    repair_review_anchors=False,
    active=None,
    reviewed=None,
):

    source = ReadingInput(
        stage, script, script_ref, readings, reading_refs, decision, approved_plan, active, reviewed
    )
    assignment = prepare(journal, generation, command, manifest, materials, source)
    invocation, profile = assignment.invocation, assignment.profile
    can_repair = repair_review_anchors and source.base in ("reader-review", "fact-review")

    def repair(attempt):
        return prepare_anchor_repair(
            journal, attempt, draft=script, draft_ref=script_ref, guard=guard, manifest=manifest
        )

    if can_repair and invocation["status"] == "validation_failed" and invocation["operation_kind"] == "role":
        invocation = repair(invocation)
    replaying_completed = invocation["status"] == "completed"
    while True:
        prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
        if invocation["status"] == "completed":
            record = journal.output(invocation)
            break
        completion = StageCompletion(journal, invocation)
        if invocation["attempt_kind"] == local_readmission.KIND:
            raw = local_readmission.saved_output(journal, invocation)
        else:
            raw = gateway.invoke(
                invocation,
                profile,
                limits=command.limits,
                totals={key: totals[key] + prior[key] for key in totals},
                guard=guard,
                manifest_snapshot=manifest,
                completion=completion,
            )
        try:
            raw = author_material.unwrap(raw, stage, manifest.get("role_projection_version"))
            if isinstance(raw, author_material.MaterialRequest):
                if command.editorial_terminal_cut:
                    raise ValueError("terminal_cut_requires_delete_or_decline")
                completion.persist()
                author_material.pause(
                    journal,
                    command,
                    invocation,
                    raw,
                    script_ref=script_ref,
                    script=script,
                    totals=totals,
                    prior=prior,
                    profile=profile,
                )

            record = record_output(journal, command, invocation, raw, manifest, materials, assignment)
        except (ValidationError, ValueError, ContractError) as error:
            invocation = completion.reject(code=str(error))

            audit_failure = (
                assignment.audit is not None
                and isinstance(error, ContractError)
                and error.code.startswith("audit_")
            )
            if can_repair and invocation["operation_kind"] == "role" and not audit_failure:
                invocation = repair(invocation)
                continue
            raise RunFailure(
                "independent_reading_output_invalid",
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        invocation = completion.accept(record)
        break

    issued = verify_record(
        journal, command, manifest, materials, assignment, invocation, record, recovered=replaying_completed
    )
    from .usage import attempt_usage

    used = attempt_usage(
        journal, invocation, profile.output_limit, manifest=manifest, just_completed=not replaying_completed
    )
    result = StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        used["input"] + prior["input"],
        used["output"] + prior["output"],
        declined=bool(assignment.revision and record["revision"]["application"].get("decline_reason")),
    )
    handoff = None
    if reviewed is not None and issued and manifest.get("reading_audit_contract") is not None:
        from .request_payload import request_payload

        handoff = Revision(reviewed, result, request_payload(issued[0]))
    return ReadingResult(
        result.record,
        result.ref,
        result.input_tokens,
        result.output_tokens_or_reservation,
        result.declined,
        handoff,
    )
