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
from tests.support.episode_editorial_recovery import UnresolvedProvider
from tests.support.episode_terminal_cut import rewrite_reply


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
    "cut_on,replacement",
    [
        (1, "The investigation followed the water."),
        (2, "The investigation followed the water."),
        (1, "The investigation followed the water to a single well."),
    ],
)
def test_reviewers_check_the_corrected_and_completed_script_together(
    repo, scope, producer, monkeypatch, cut_on, replacement
):
    model = ShorteningWriter(cut_on, replacement)
    config, runner, *_ = setup_episode(repo, scope, producer, monkeypatch, models=model)
    prepare(repo, scope[0], config)
    row = runner.run()
    assert row["status"] == "assembled"
    assert row["progress"]["revisions_used"] == cut_on
    run_id = UUID(row["progress"]["writing_run_id"])
    journal = WritingJournal(repo, scope[0])
    outcome = read_outcome(journal, run_id)
    minimum = journal.manifest(run_id)["solo_word_budget"]["minimum_words"]
    assert outcome["status"] == "keep"
    assert word_count(outcome["output"]) == minimum
    assert outcome["output"]["utterances"][0]["text"] == replacement

    requests = {
        body["metadata"]["podgen_stage"]: request_payload(body)
        for body in model.requests
        if body["metadata"].get("podgen_source_turn", "0") == "0"
    }
    expansions = [stage for stage in requests if stage.startswith("revise-expand-")]
    missing = minimum - len(replacement.split())
    assert expansions == ([f"revise-expand-{cut_on}"] if missing else [])
    if missing:
        brief = requests[expansions[0]]
        assert brief["script"]["utterances"][0]["text"] == replacement
        assert brief["revision_operation"]["words_missing"] == missing
        assert "act_guidance" not in brief["editorial_frame"] and brief["research_contents"]
        assert brief["edit_history"] == [
            {key: task[key] for key in ("origin", "problem", "action")}
            for index in range(1, cut_on + 1)
            for task in requests[f"revise-{index}"]["revision_tasks"]
        ]
        assert [item["action"] for item in brief["edit_history"] if item["origin"] == "reader"] == [
            "Cut the itinerary and the dates.",
            "Remove the remaining list of dates.",
        ][:cut_on]
        assert not brief.get("revision_tasks")
    for role in ("reader", "fact"):
        data = requests[f"{role}-review-{cut_on}"]
        assert word_count(data["script"]) == minimum
        assert data["script"]["utterances"][0]["text"] == replacement
        context = data["audit_context"]
        expected = ["reader", "fact"] if role == "reader" else ["fact"]
        assert [task["origin"] for task in context["assignments"]] == expected
        assert "edit_history" not in data
        assert bool(context["revision_operation"].get("subsequent_expansion")) == bool(missing)
    count = len(model.requests)
    assert runner.run() == row and len(model.requests) == count
    if missing:
        check_preview(repo, journal, run_id, cut_on)


def check_preview(repo, journal, run_id, number):
    command = WritingRunCommand.model_validate(journal.manifest(run_id)["command"])
    generation = generation_repo(repo)
    materials = RunMaterials(repo, generation).load(command)
    draft = journal.output(journal.invocation(run_id, "draft"))
    plan = journal.read(RuntimeRef.model_validate(draft["accepted_plan_ref"]))["output"]
    for stage in (f"revise-expand-{number}", f"reader-review-{number}", f"fact-review-{number}"):
        invocation = journal.invocation(run_id, stage)
        request = journal.request(invocation)
        source = journal.output(invocation)["script_ref"]
        inputs = dict(draft=journal.read(RuntimeRef.model_validate(source))["output"])
        if stage.startswith("revise-"):
            inputs["approved_plan"] = plan
        snapshot = load_preview_snapshot(journal, generation, run_id, stage, materials)
        profile = load_profile(generation, command.project_id, profile_for(command, stage), stage)
        assert preview_request(run_id, stage, profile, materials, snapshot=snapshot, **inputs) == request


def test_shortfall_after_last_ordinary_cut_still_requires_audio_confirmation(
    repo, scope, producer, monkeypatch
):
    model = ShorteningWriter(2, "The investigation followed the water.")
    model.writer.fill_shortfall = False
    config, runner, _, _, speech, _ = setup_episode(repo, scope, producer, monkeypatch, models=model)
    prepare(repo, scope[0], config)
    row = runner.run()
    assert row["status"] == "needs_attention"
    assert row["progress"]["error_code"] == "episode_short_script_confirmation_required"
    assert row["progress"]["shortfall"]["current_words"] == 5
    assert row["progress"]["revisions_used"] == 2
    assert not speech.calls
