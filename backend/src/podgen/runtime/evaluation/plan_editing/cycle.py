"""A complete, bounded editorial decision about one immutable plan version."""

from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.runtime.evaluation.plan_decisions import decision_ref
from podgen.writing.plan_editing import BLIND, DIRECT, JUDGMENT, ORDINARY, VERSION
from podgen.writing.plan_editing.readings import combine, direct, observations
from podgen.writing.plan_editing.recheck import comparison


@dataclass(frozen=True)
class Assessment:
    candidate: dict
    candidate_ref: dict
    record: dict
    ref: dict

    @property
    def tasks(self):
        return self.record["assignments"]

    @property
    def output(self):
        return self.record["output"]

    def history(self, after, role):
        return comparison(self.candidate, after, self.tasks, self.record[role], role)


def assess(call, journal, run_id, index, candidate, candidate_ref, previous=None, *, policy=VERSION):
    general_inputs = {"revision_check": previous.history(candidate, "ordinary")} if previous else {}
    base = {"candidate": candidate, "candidate_ref": candidate_ref}
    history_ref = previous.ref if previous else None
    ordinary, ordinary_ref = call(
        ORDINARY[index],
        **base,
        editorial_inputs=general_inputs,
        dependencies={"previous_review": history_ref},
    )
    blind_ref = judgment_ref = None
    qualified = {"decision": "accept", "findings": []}
    if ordinary["decision"] != "needs_research":
        blind, blind_ref = call(BLIND[index], **base)
        if policy == DIRECT:
            qualified = direct(blind, final=index == len(ORDINARY) - 1)
        old_tasks = previous.tasks if previous else []
        if policy != DIRECT and (
            blind["findings"] or any(row["reading"] == "qualifications" for row in old_tasks)
        ):
            inputs = {"independent_current_reading": observations(blind)}
            if previous:
                inputs["revision_check"] = previous.history(candidate, "qualifications")
            qualified, judgment_ref = call(
                JUDGMENT[index],
                **base,
                editorial_inputs=inputs,
                dependencies={"previous_review": history_ref, "independent_reading": blind_ref},
            )
    combined, tasks = combine(ordinary, qualified)
    ref = decision_ref(ordinary_ref)
    record = dict(
        contract=policy,
        run_id=str(run_id),
        stage=ORDINARY[index],
        candidate_plan_ref=candidate_ref,
        candidate_plan_hash=digest(candidate),
        previous_review_ref=history_ref,
        ordinary_ref=ordinary_ref,
        independent_ref=blind_ref,
        judgment_ref=judgment_ref,
        ordinary=ordinary,
        qualifications=qualified,
        assignments=tasks,
        output=combined,
    )
    journal.record(record, record_id=ref.record_id)
    return Assessment(candidate, candidate_ref, record, ref.model_dump(mode="json"))


def run(call, journal, command, manifest, materials):
    from podgen.writing.plan_editing import POLISH
    from podgen.writing.plan_editing.polish import fields

    from ..contracts import RunFailure
    from ..plan_clearance import has_blocking_requests

    def ready(candidate):
        if has_blocking_requests(candidate):
            raise RunFailure("planning_needs_research", run_id=command.run_id)

    policy = command.plan_editorial_policy
    if command.planning_parent_run_id is None:
        candidate, candidate_ref = call("plan")
        ready(candidate)
        assessment = assess(call, journal, command.run_id, 0, candidate, candidate_ref, policy=policy)
    else:
        from ..planning_continuation.source import verify

        seed, record = verify(journal, command, manifest, materials)
        binding = manifest["planning_continuation"]
        assessment = Assessment(
            seed["output"], binding["candidate_plan_ref"], record, binding["plan_review_ref"]
        )
    if assessment.output["decision"] == "revise" and command.max_plan_revisions:
        candidate, candidate_ref = call(
            "plan-revise",
            candidate=assessment.candidate,
            candidate_ref=assessment.candidate_ref,
            review=assessment.output,
            review_ref=assessment.ref,
        )
        ready(candidate)
        assessment = assess(
            call, journal, command.run_id, 1, candidate, candidate_ref, assessment, policy=policy
        )
        tasks = assessment.tasks
        if (
            assessment.output["decision"] == "revise"
            and tasks
            and all(t["reading"] == "qualifications" for t in tasks)
        ):
            locations = fields(candidate, tasks)
            if locations:
                edited, edited_ref = call(
                    POLISH,
                    candidate=candidate,
                    candidate_ref=candidate_ref,
                    review=assessment.output,
                    review_ref=assessment.ref,
                    editorial_inputs={"authorized_fields": locations, "assignments": tasks},
                )
                if edited.get("complete") is not False:
                    assessment = assess(
                        call, journal, command.run_id, 2, edited, edited_ref, assessment, policy=policy
                    )
    return assessment.candidate, assessment.candidate_ref, assessment.output, assessment.ref
