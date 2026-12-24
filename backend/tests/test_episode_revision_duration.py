"""A cut can put a previously adequate solo script below its spoken duration."""

import json
from uuid import UUID

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.episodes.production.prepare import prepare
from podgen.runtime.editorial.contracts import WritingRunCommand
from podgen.runtime.editorial.inputs import RunMaterials, generation_repo
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.outcome import read_outcome
from podgen.runtime.editorial.profiles import load_profile
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.editorial.workflow import profile_for
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.evaluation.preview_snapshot import load_preview_snapshot
from podgen.writing.duration_views import word_count
from tests.episode_production_support import setup_episode
from tests.reading_audit_cases import report
from tests.research_material_provider import ResearchProvider
from tests.support.author_rewrite import rewrite_reply
from tests.support.episode_editorial_recovery import UnresolvedProvider


def test_accepted_short_draft_is_developed_once_and_then_reviewed(repo, scope, producer, monkeypatch):
    model = ResearchProvider()
    model.require_first_fact_edit = False
    config, runner, *_ = setup_episode(repo, scope, producer, monkeypatch, models=model)
    prepare(repo, scope[0], config.model_copy(update={"min_seconds": 6}))
    row = runner.run()
    assert row["status"] == "assembled"
    assert row["progress"]["revisions_used"] == 1
    commissions = {
        b["metadata"]["podgen_stage"]: b
        for b in model.requests
        if b["metadata"]["podgen_stage"].startswith("revise-") and b["metadata"]["podgen_source_turn"] == "0"
    }
    assert set(commissions) == {"revise-1"}
    request = commissions["revise-1"]
    instructions = request["instructions"]
    assert "revision_operation.shortfall" in instructions and "target_words" in instructions
    assert "estimated_word_target" not in instructions
    assert "replace_whole" not in instructions and "insert_before" not in instructions
    brief = request_payload(request)
    assert not brief["revision_tasks"]
    gap = brief["revision_operation"]["shortfall"]
    assert gap["current_words"] < gap["minimum_words"] <= gap["target_words"]
    for role in ("reader", "fact"):
        body = next(b for b in model.requests if b["metadata"]["podgen_stage"] == f"{role}-review-1")
        assert word_count(request_payload(body)["script"]) == gap["target_words"]


class ShorteningWriter(UnresolvedProvider):
    def __init__(self, cut_on, replacement):
        super().__init__()
        self.cut_on = cut_on
        self.replacement = replacement

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        if stage == "reader-review" or (stage == "reader-review-1" and self.cut_on == 2):
            data = request_payload(body)
            followup = stage == "reader-review-1"
            review = report(data["script"], context=data["audit_context"], required=True, still_open=followup)
            first = review["findings"][0]
            first["requested_change"] = (
                "Remove the remaining list of dates." if followup else "Cut the itinerary and the dates."
            )
            if not followup:
                review["findings"].append(
                    dict(first, priority="optional", requested_change="Change the tone.")
                )
                review["finding_links"].append(dict(finding_index=1, decision_ids=["D1"]))
            return rewrite_reply(body, json.loads(reply.body), review)
        if stage != f"revise-{self.cut_on}":
            return reply
        self.allow_finish = True
        envelope = json.loads(reply.body)
        result = json.loads(envelope["output"][0]["content"][0]["text"])["result"]
        result["edits"][0]["text"] = self.replacement
        return rewrite_reply(body, envelope, result)


@pytest.mark.parametrize(
    "replacement",
    ["The investigation followed the water.", "The investigation followed the water to a single well."],
)
def test_reviewers_check_each_cut_before_commissioning_further_work(
    repo, scope, producer, monkeypatch, replacement
):
    model = ShorteningWriter(1, replacement)
    config, runner, *_ = setup_episode(repo, scope, producer, monkeypatch, models=model)
    prepare(repo, scope[0], config)
    row = runner.run()
    assert row["status"] == "assembled"
    run_id = UUID(row["progress"]["writing_run_id"])
    journal = WritingJournal(repo, scope[0])
    outcome = read_outcome(journal, run_id)
    minimum = journal.manifest(run_id)["solo_word_budget"]["minimum_words"]
    assert outcome["status"] == "keep"
    expected_words = (
        journal.manifest(run_id)["solo_word_budget"]["target_words"]
        if len(replacement.split()) < minimum
        else minimum
    )
    assert word_count(outcome["output"]) == expected_words
    assert outcome["output"]["utterances"][0]["text"] == replacement

    requests = {
        body["metadata"]["podgen_stage"]: request_payload(body)
        for body in model.requests
        if body["metadata"].get("podgen_source_turn", "0") == "0"
    }
    missing = minimum - len(replacement.split())
    assert row["progress"]["revisions_used"] == (2 if missing else 1)
    assert {stage for stage in requests if stage.startswith("revise-")} == (
        {"revise-1", "revise-2"} if missing else {"revise-1"}
    )
    repair = requests["revise-1"]
    assert repair["duration_context"]["estimated_word_target"] >= minimum
    assert [t["action"] for t in repair["revision_tasks"] if t["origin"] == "reader"] == [
        "Cut the itinerary and the dates."
    ]
    if missing:
        brief = requests["revise-2"]
        gap = brief["revision_operation"]["shortfall"]
        assert gap == dict(
            current_words=len(replacement.split()), minimum_words=minimum, target_words=expected_words
        )
        assert brief["accepted_plan"]["acts"] and brief["research_contents"]
        assert not brief["revision_tasks"]
    for role in ("reader", "fact"):
        data = requests[f"{role}-review-1"]
        assert word_count(data["script"]) == len(replacement.split())
        assert data["script"]["utterances"][0]["text"] == replacement
        context = data["audit_context"]
        expected = ["reader", "fact"] if role == "reader" else ["fact"]
        assert [task["origin"] for task in context["assignments"]] == expected
        if missing:
            assert data["script"] == brief["script"]
            assert word_count(requests[f"{role}-review-2"]["script"]) == expected_words
    count = len(model.requests)
    assert runner.run() == row and len(model.requests) == count
    if missing:
        check_preview(repo, journal, run_id)


def check_preview(repo, journal, run_id):
    command = WritingRunCommand.model_validate(journal.manifest(run_id)["command"])
    generation = generation_repo(repo)
    materials = RunMaterials(repo, generation).load(command)
    draft = journal.output(journal.invocation(run_id, "draft"))
    plan = journal.read(RuntimeRef.model_validate(draft["accepted_plan_ref"]))["output"]
    for stage in ("revise-2", "reader-review-2", "fact-review-2"):
        invocation = journal.invocation(run_id, stage)
        request = journal.request(invocation)
        source = journal.output(invocation)["script_ref"]
        inputs = dict(draft=journal.read(RuntimeRef.model_validate(source))["output"])
        if stage.startswith("revise-"):
            inputs["approved_plan"] = plan
            for role in ("reader", "fact"):
                feedback = journal.output(journal.invocation(run_id, f"{role}-review-1"))
                inputs[f"{role}_feedback"] = feedback["output"]
        snapshot = load_preview_snapshot(journal, generation, run_id, stage, materials)
        profile = load_profile(generation, command.project_id, profile_for(command, stage), stage)
        assert preview_request(run_id, stage, profile, materials, snapshot=snapshot, **inputs) == request


def test_shortfall_after_last_ordinary_cut_still_requires_audio_confirmation(
    repo, scope, producer, monkeypatch
):
    model = ShorteningWriter(2, "The investigation followed the water.")

    config, runner, _, _, speech, _ = setup_episode(repo, scope, producer, monkeypatch, models=model)
    prepare(repo, scope[0], config)
    row = runner.run()
    assert row["status"] == "needs_attention"
    assert row["progress"]["error_code"] == "episode_short_script_confirmation_required"
    assert row["progress"]["shortfall"]["current_words"] == 5
    assert row["progress"]["revisions_used"] == 2
    assert not speech.calls
    assert not any(b["metadata"]["podgen_stage"] == "revise-3" for b in model.requests)
    for role in ("reader", "fact"):
        body = next(b for b in model.requests if b["metadata"]["podgen_stage"] == f"{role}-review-2")
        assert word_count(request_payload(body)["script"]) == 5
