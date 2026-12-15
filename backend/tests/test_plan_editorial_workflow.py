"""Real journal, frozen requests, planner ownership and bounded decisions including recovery."""

import json
from copy import deepcopy
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.runtime.evaluation.contracts import WritingRunCommand
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.planning import verify_clearance
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.evaluation.preview_snapshot import load_preview_snapshot
from podgen.runtime.evaluation.profiles import load_profile
from podgen.runtime.evaluation.service import WritingEvaluation
from podgen.runtime.models.contracts import WireReply
from podgen.writing import plan_editing as policy
from tests.planning_continuation_cases import ContinuationProvider
from tests.stage_pause import pause_before_count
from tests.support.editorial_independence import payload, prepare
from tests.support.own_plan import own_dataset as own_dataset


class Editor(ContinuationProvider):
    def __init__(self, local):
        super().__init__(decision="accept")
        self.local = local

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        data = payload(body)
        if stage == "plan-revise":
            assert len(data["revision_guidance"]["findings"]) == 1
        if stage in ("plan", "plan-revise", "plan-review"):
            return super().submit(body, client_request_id=client_request_id)
        self.requests.append(deepcopy(body))
        finding = dict(
            targets=["/plan/route_summary"],
            observation="This repeats the same qualification.",
            requested_change="Use the scope once where the claim is made.",
        )
        if stage in policy.BLIND:
            assert set(data) == {"plan", "output_language"}
            result = {"findings": [] if stage == policy.BLIND[-1] else [finding]}
        elif stage in policy.JUDGMENT:
            mandatory = self.local and stage != policy.JUDGMENT[-1]
            prior = data.get("revision_check", {}).get("your_assignment_ids", [])
            results = [
                dict(
                    assignment_id=i,
                    outcome="achieved",
                    judgment="The old repetition is gone.",
                    followup_finding=None,
                )
                for i in prior
            ]
            candidates = data["independent_current_reading"]
            result = dict(
                candidate_results=[
                    dict(
                        candidate_id=c["id"],
                        verdict="required" if mandatory else "dismissed",
                        judgment="The second occurrence interrupts the claim."
                        if mandatory
                        else "This is a writer's instruction.",
                        followup_finding=0 if mandatory else None,
                    )
                    for c in candidates
                ],
                assignment_results=results,
                decision="revise" if mandatory else "accept",
                findings=[
                    dict(
                        **finding,
                        priority="important",
                        origin="previously_present" if not prior else "introduced_or_regression",
                    )
                ]
                if mandatory
                else [],
            )
        elif stage == policy.POLISH:
            assert list(data["authorized_fields"].values()) == finding["targets"]
            result = dict(
                complete=True,
                fields=[dict(field="F1", value="The source establishes the scope once.")],
                reason="The local assignment is complete.",
            )
        else:
            assert stage in policy.ORDINARY[1:]
            check = data["revision_check"]
            assert (
                check["your_assignment_ids"] == [] and check["assignments"][0]["reading"] == "qualifications"
            )
            assert check["previous_values"] and "independent_current_reading" not in data
            result = dict(
                assignment_results=[],
                decision="accept",
                decision_reason="The complete route holds.",
                listener_answer="The episode answers the question.",
                strengths=[],
                findings=[],
                research_requests=[],
                duration_note="The timing works.",
            )
        from jsonschema import Draft202012Validator

        Draft202012Validator(body["text"]["format"]["schema"]).validate(result)
        return WireReply(
            json.dumps(
                dict(
                    id="resp_" + stage,
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(
                            type="message",
                            role="assistant",
                            content=[dict(type="output_text", text=json.dumps(result))],
                        )
                    ],
                    usage=dict(input_tokens=100, output_tokens=100),
                )
            ).encode()
        )


@pytest.mark.parametrize("local", [False, True], ids=["good-plan", "confirmed-local-regression"])
def test_complete_approval_and_resume(own_dataset, tmp_path, monkeypatch, local):
    repo, project, _, writer, planner = own_dataset
    _, _, _, _, ref = prepare(own_dataset, "snow-pump", tmp_path, monkeypatch)
    command = WritingRunCommand(
        behavior_profile="existing/1",
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="snow-pump",
        author_ref=RuntimeRef.model_validate_json(ref.read_bytes()),
        writer_profile_ref=writer,
        reviewer_profile_ref=writer,
        planner_profile_ref=planner,
        plan_reviewer_profile_ref=planner,
        plan_mode="own-plan",
        plan_editorial_policy=policy.VERSION,
    )
    journal = EvaluationJournal(repo, project)
    provider = Editor(local)
    run = WritingEvaluation(repo, lambda _: provider)
    paused_stage = policy.JUDGMENT[-1] if local else policy.JUDGMENT[0]
    with pause_before_count(command.run_id, paused_stage):
        run.run(command, stop_after_plan=True)
    paused = journal.invocation(command.run_id, paused_stage)
    assert paused["status"] != "completed" and not paused["provider_response_id"]
    result = run.run(command, stop_after_plan=True)
    assert result["status"] == "plan_ready"
    templates = journal.manifest(command.run_id)["prompt_refs"]
    assert all(templates[s] == templates[policy.BLIND[0]] for s in policy.BLIND)
    proof = verify_clearance(journal, command.run_id)
    record = journal.read(RuntimeRef.model_validate(proof["plan_review_ref"]))
    assert record["output"]["decision"] == "accept" and record["assignments"] == []
    stages = [r["metadata"]["podgen_stage"] for r in provider.requests]
    assert stages == list(policy.stages())[: len(stages)]
    assert (policy.POLISH in stages) == local
    assert ("plan-revise" in stages) == local
    if local:
        pre = journal.output(journal.invocation(command.run_id, "plan-revise"))["output"]
        polished = journal.output(journal.invocation(command.run_id, policy.POLISH))["output"]
        assert polished != pre
        polished["plan"]["route_summary"] = pre["plan"]["route_summary"]
        assert polished == pre
    for stage in stages:
        if stage not in (*policy.BLIND, *policy.JUDGMENT, *policy.ORDINARY, policy.POLISH):
            continue
        inv = journal.invocation(command.run_id, stage)
        row = journal.output(inv)
        candidate = journal.read(RuntimeRef.model_validate(row["candidate_plan_ref"]))["output"]
        mats = run.materials.load(command)
        snapshot = load_preview_snapshot(journal, run.generation, command.run_id, stage, mats)
        profile = load_profile(run.generation, project, planner, stage)
        assert preview_request(
            command.run_id, stage, profile, mats, snapshot=snapshot, candidate=candidate
        ) == journal.request(inv)
        if stage == policy.ORDINARY[0]:
            fresh = preview_request(
                command.run_id,
                stage,
                profile,
                mats,
                behavior_profile=command.behavior_profile,
                plan_editorial_policy=policy.VERSION,
                candidate=candidate,
            )
            assert fresh == journal.request(inv)
        if stage == policy.BLIND[0]:
            initial = preview_request(
                command.run_id, stage, profile, mats, behavior_profile="existing/1", candidate=candidate
            )
            assert initial == journal.request(inv)
    with journal.lock(command.run_id), pytest.raises(Conflict, match="evaluation_run_busy"):
        run.run(command, stop_after_plan=True)
    assert run.run(command, stop_after_plan=True) == result
    assert len(provider.requests) == len(stages)
