"""Bounded own-plan evaluation. A model decision is not canonical production acceptance."""

from .contracts import RunFailure
from .plan_clearance import clearance_ref, has_blocking_requests, record
from .plan_clearance import verify_clearance as verify_clearance
from .planning_stage import _LOAD_REFERENCES, execute_planning_stage


def execute_planning(
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    outputs,
    records,
    totals,
    guard,
    references=_LOAD_REFERENCES,
):
    def call(stage, **bindings):
        guard.prepare_stage()
        result = execute_planning_stage(
            stage,
            journal=journal,
            gateway=gateway,
            generation=generation,
            command=command,
            manifest=manifest,
            materials=materials,
            references=references,
            totals=totals,
            guard=guard,
            **bindings,
        )
        outputs[stage] = result.output
        records[stage] = result.ref.model_dump(mode="json")
        totals["input"] += result.input_tokens
        totals["output"] += result.output_tokens_or_reservation
        return result.output, records[stage]

    if command.plan_editorial_policy:
        from .plan_editing.cycle import run

        candidate, candidate_ref, review, review_ref = run(call, journal, command, manifest, materials)
    else:
        candidate, candidate_ref, review, review_ref = _original(call, journal, command, manifest, materials)
    proof = record(journal, command, records, candidate, candidate_ref, review, review_ref)
    from .research_selection import capture

    capture(journal, command.run_id, proof)
    return dict(
        plan_mode="own-plan",
        accepted_plan=candidate,
        accepted_plan_ref=candidate_ref,
        accepted_plan_hash=proof["candidate_plan_hash"],
        plan_review=review,
        plan_review_ref=review_ref,
        planning_clearance_ref=clearance_ref(command.run_id).model_dump(mode="json"),
    )


def _original(call, journal, command, manifest, materials):
    if command.planning_parent_run_id is not None:
        from .planning_continuation.source import verify

        seed, assessment = verify(journal, command, manifest, materials)
        candidate, review = seed["output"], assessment["output"]
        binding = manifest["planning_continuation"]
        candidate_ref, review_ref = binding["candidate_plan_ref"], binding["plan_review_ref"]
    else:
        candidate, candidate_ref = call("plan")
        if has_blocking_requests(candidate):
            raise RunFailure("planning_needs_research", run_id=command.run_id)
        review, review_ref = call("plan-review", candidate=candidate, candidate_ref=candidate_ref)
    if review["decision"] == "revise" and not has_blocking_requests(review) and command.max_plan_revisions:
        candidate, candidate_ref = call(
            "plan-revise",
            candidate=candidate,
            candidate_ref=candidate_ref,
            review=review,
            review_ref=review_ref,
        )
        if has_blocking_requests(candidate):
            raise RunFailure("planning_needs_research", run_id=command.run_id)
        review, review_ref = call("plan-review-revised", candidate=candidate, candidate_ref=candidate_ref)
    return candidate, candidate_ref, review, review_ref
