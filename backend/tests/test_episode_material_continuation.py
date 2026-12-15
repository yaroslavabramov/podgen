"""Native tool handoffs and terminal author/reviewer requests retain exact plans and paid work."""

import io
import json
from uuid import UUID, uuid4

import pytest

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.service import EpisodeProduction
from podgen.episodes.production.writing import saved_command
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.transport import Response
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reusable_plan import export_plan_ref
from podgen.runtime.models.contracts import WireReply
from tests.episode_production_support import REPORT, setup_episode
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider
from tests.revision_providers import reply
from tests.source_acquisition_support import ARTICLE

QUESTION = dict(
    question="Which observation established the chronology?",
    why_needed="The connecting observation is missing.",
)


def completed(*, targeted=False):
    text = (
        json.dumps(
            dict(
                answer="The retained account.",
                limitations="",
                evidence=[
                    dict(
                        url="https://example.com/article", quote=ARTICLE[:80], relation="The original words."
                    )
                ],
            )
        )
        if targeted
        else REPORT
    )
    return response("completed", steps=[dict(type="model_output", content=[dict(type="text", text=text)])])


class MaterialProvider(ResearchProvider):
    def __init__(self, stage):
        super().__init__()
        self.request_stage, self.requested = stage, False

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        turn = int(body["metadata"].get("podgen_source_turn", 0))
        if not self.requested and stage == self.request_stage and (stage != "fact-review" or turn > 0):
            self.requested = True
            if stage in ("draft", "revise-1"):
                self.requests.append(body)
                return reply(body, dict(material_request=QUESTION))
            raw = super().submit(body, client_request_id=client_request_id)
            value = json.loads(raw.body)
            text = value["output"][0]["content"][0]
            review = json.loads(text["text"])
            anchors = review["audit"]["claim_checks"][0]["anchors"]
            review["research_requests"] = [
                dict(QUESTION, anchors=anchors),
                dict(question="Which source dates the trial?", why_needed="Check the date.", anchors=anchors),
            ]
            text["text"] = json.dumps(review)
            return WireReply(json.dumps(value).encode())
        return super().submit(body, client_request_id=client_request_id)


@pytest.mark.parametrize("stage", ["draft", "revise-1", "fact-review", "fact-review-1"])
def test_terminal_material_continuation_reuses_accepted_plan_and_bounded_revision_allowance(
    repo, scope, producer, monkeypatch, stage
):
    config, runner, _, _, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    if stage.startswith("fact-review"):
        # Exercise a persisted terminal review outcome, as retained older runs
        # produce. Current tool handoffs have their separate native-path test.
        monkeypatch.setattr(
            "podgen.runtime.models.research_tool_gateway.structured_requests", lambda *args: []
        )
        from podgen.research.materials.orders import KEY

        create = EvaluationJournal.create_run

        def legacy_manifest(self, command, manifest):
            manifest = dict(manifest)
            manifest.pop(KEY, None)
            return create(self, command, manifest)

        monkeypatch.setattr(EvaluationJournal, "create_run", legacy_manifest)
    models = MaterialProvider(stage)
    runner.writer.provider_factory = lambda _: models
    hosted = Provider(completed(), response(), completed())
    runner.research_provider = hosted
    prepare(repo, scope[0], config)
    waiting = runner.run(wait=False)
    assert waiting["phase"] == "terminal_materials" and waiting["status"] == "waiting"
    progress = waiting["progress"]
    parent = UUID(progress["writing_run_id"])
    journal = EvaluationJournal(repo, scope[0])
    original = digest(journal.manifest(parent))
    plan_ref = export_plan_ref(journal, parent)
    original_script = progress["continuation_script_ref"]
    if stage == "draft":
        assert original_script is None
    else:
        assert original_script is not None
    assert not speech.calls and len(progress["research_jobs"]) == 2
    child = ResearchJournal(repo, scope[0], UUID(progress["research_jobs"][1]))
    assignment = child.get("manifest")["config"]["assignment"]["user_request"]
    assert QUESTION["question"] in assignment
    if stage.startswith("fact-review"):
        assert "Which source dates the trial?" in assignment
    before = len(models.requests)
    result = runner.run()
    assert result["status"] == "assembled"
    continuation = saved_command(repo, scope[0], UUID(result["progress"]["writing_run_id"]))
    assert continuation.material_parent_run_id == parent
    assert continuation.plan_mode == "fixed-plan" and continuation.fixed_plan_input_ref == plan_ref
    assert (
        continuation.initial_script_ref is None
        if original_script is None
        else continuation.initial_script_ref.model_dump(mode="json") == original_script
    )
    assert continuation.max_script_revisions == (1 if stage == "fact-review-1" else 2)
    assert digest(journal.manifest(parent)) == original
    assert len(result["progress"]["research_jobs"]) == 2
    assert [name for name, _ in hosted.calls] == ["submit", "submit", "get"]
    continued_stages = [body["metadata"]["podgen_stage"] for body in models.requests[before:]]
    assert not any(name.startswith("plan") for name in continued_stages)
    assert ("draft" in continued_stages) == (stage == "draft")
    assert result["progress"]["revisions_used"] == (2 if stage == "fact-review-1" else 1)


class ToolHandoffProvider(ResearchProvider):
    def __init__(self):
        super().__init__()
        self.requested = set()

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        turn = int(body["metadata"].get("podgen_source_turn", 0))
        if stage in ("plan", "fact-review") and turn == 1 and stage not in self.requested:
            self.requested.add(stage)
            self.requests.append(body)
            args = dict(question=f"Question for {stage}?", reason="Missing a dated observation.")
            definition = next(t for t in body["tools"] if t.get("name") == "request_research")
            if "anchors" in definition["parameters"]["properties"]:
                from podgen.runtime.evaluation.request_payload import request_payload

                script = request_payload(
                    dict(body, input=[item for item in body["input"] if item.get("role") == "user"])
                )["script"]
                args["anchors"] = [dict(utterance_index=0, quote=script["utterances"][0]["text"])]
            return WireReply(
                json.dumps(
                    dict(
                        id=f"resp_{stage}_handoff",
                        status="completed",
                        model=body["model"],
                        metadata=body["metadata"],
                        output=[
                            dict(
                                type="function_call",
                                status="completed",
                                name="request_research",
                                call_id=f"{stage}_question",
                                arguments=json.dumps(args),
                            )
                        ],
                        usage=dict(input_tokens=100, output_tokens=100),
                    )
                ).encode()
            )
        return super().submit(body, client_request_id=client_request_id)


def test_fact_handoff_resumes_same_job_and_plan_after_empty_poll(repo, scope, producer, monkeypatch):
    # A run pinned to the researcher for open questions only: the planner's question goes to the
    # line researcher; the script-bound fact question is a hosted job whose empty poll and timeout
    # must not repeat work.
    from podgen.research.line import pinning

    monkeypatch.setattr(pinning, "VERSION", pinning.OPEN_QUESTIONS)
    config, runner, _, _, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    config = config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(max_research_jobs=3)))
    )
    project = scope[0]
    empty = repo.save_blob(project, io.BytesIO(b""), "application/json")
    private = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    repo.append_runtime(project, private, dict(body=empty.model_dump(mode="json")), audience="evaluator")
    models = ToolHandoffProvider()
    runner.writer.provider_factory = lambda _: models
    hosted = Provider(
        completed(),
        response(),
        Response(None, {}, b"", False, "ReadTimeout"),
        completed(targeted=True),
    )
    runner.research_provider = hosted
    line = LineModel()
    runner.line_client = line
    prepare(repo, project, config)
    waiting = runner.run(wait=False)
    assert (waiting["status"], waiting["phase"]) == ("waiting", "research_handoff")
    progress = waiting["progress"]
    run = UUID(progress["writing_run_id"])
    journal = EvaluationJournal(repo, project)
    clearance = export_plan_ref(journal, run)
    accepted = journal.read(clearance)
    before_resume = len(models.requests)
    child = ResearchJournal(repo, project, UUID(progress["pending_research_run_id"]))

    with pytest.raises(ContractError, match="episode_research_ReadTimeout"):
        runner.run(wait=False)
    stopped = runner.journal.read()
    assert (stopped["status"], stopped["phase"]) == ("needs_attention", "research_handoff")
    assert stopped["progress"]["pending_research_run_id"] == str(child.run_id)
    receipt = child.get("exchange:2:receipt")
    assert receipt["error"] == "ReadTimeout" and receipt["raw_response_blob"] is None
    assert not speech.calls

    runner.journal.request("running")
    restarted = EpisodeProduction(
        repo,
        project,
        config.run_id,
        research_provider=hosted,
        model_provider=lambda _: models,
        audio_transport=speech,
        line_client=line,
    )
    result = restarted.run()
    assert result["status"] == "assembled" and models.requested == {"plan", "fact-review"}
    jobs = result["progress"]["research_jobs"]
    assert jobs == progress["research_jobs"] and len(set(jobs)) == 3
    assert [name for name, _ in hosted.calls] == ["submit", "submit", "get", "get"]
    assert len(line.bodies) == 2
    assert child.head()["submissions"] == 1 and child.head()["current"]["status"] == "completed"
    request = child.get("manifest")["request"]
    assert [args[:2] for _, args in hosted.calls[-2:]] == [(request, "job/one")] * 2
    questions = [
        ResearchJournal(repo, project, UUID(run_id)).get("manifest")["config"]["assignment"]["user_request"]
        for run_id in jobs[1:]
    ]
    assert questions == ["Question for plan?", "Question for fact-review?"]
    assert result["progress"]["writing_runs"] == [str(run)]
    assert export_plan_ref(journal, run) == clearance and journal.read(clearance) == accepted
    resumed = [body["metadata"]["podgen_stage"] for body in models.requests[before_resume:]]
    assert not any(stage.startswith("plan") for stage in resumed)
    assert sum(body["metadata"]["podgen_stage"] == "draft" for body in models.requests) == 1


class LineModel:
    """Open the retained article. Only the evidence task returns a quote."""

    def __init__(self):
        self.bodies = []

    def create(self, body):
        self.bodies.append(body)
        n = len(self.bodies)
        usage = dict(input_tokens=1000, output_tokens=100, input_tokens_details=dict(cached_tokens=0))
        if "previous_response_id" not in body:
            call = dict(
                type="function_call",
                call_id="read-article",
                name="read_url",
                arguments=json.dumps(dict(url="https://example.com/article", start=0)),
            )
            return dict(id="line_1", status="completed", output=[call], usage=usage)
        found = [
            dict(
                title="The chronology",
                what="The document explains the chronology.",
                significance="It fills the act.",
                url="https://example.com/article",
                quote=ARTICLE[:60],
            )
        ]
        from podgen.research.line.instructions import SYNTHESIS_INSTRUCTIONS

        if body["instructions"] == SYNTHESIS_INSTRUCTIONS:
            del found[0]["quote"]
        text = json.dumps(dict(findings=found, leads=[]))
        message = dict(type="message", content=[dict(type="output_text", text=text)])
        return dict(id=f"line_{n}", status="completed", output=[message], usage=usage)


def test_planner_and_fact_questions_are_answered_by_the_line_researcher_inside_the_episode(
    repo, scope, producer, monkeypatch
):
    from podgen.research.line import pinning
    from podgen.research.line.instructions import BOUND_INSTRUCTIONS, SYNTHESIS_INSTRUCTIONS

    monkeypatch.setattr(pinning, "VERSION", pinning.SYNTHESIS)

    config, runner, _, _, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    config = config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(max_research_jobs=3)))
    )
    project = scope[0]
    models, line = ToolHandoffProvider(), LineModel()
    runner.writer.provider_factory = lambda _: models
    runner.line_client = line
    hosted = Provider(completed())
    runner.research_provider = hosted
    prepare(repo, project, config)
    result = runner.run()
    assert result["status"] == "assembled" and models.requested == {"plan", "fact-review"}
    jobs = [ResearchJournal(repo, project, UUID(run_id)) for run_id in result["progress"]["research_jobs"]]
    configs = [job.get("manifest")["config"] for job in jobs]
    assert [c["profile"].get("provider", "gemini") for c in configs] == [
        "gemini",
        "line-research",
        "line-research",
    ]
    # Only the dossier was hosted research; both questions went to the line researcher.
    assert [name for name, _ in hosted.calls] == ["submit"]
    # Each commission reads the article and answers once.
    assert len(line.bodies) == 4 and line.bodies[0]["model"] == "gpt-6.1-terra"
    assert [c["instructions"] for c in configs[1:]] == [SYNTHESIS_INSTRUCTIONS, BOUND_INSTRUCTIONS]
    assert configs[2]["profile"]["max_passes"] == 1 and "script_context" in configs[2]["assignment"]
    findings = jobs[1].get("result")["line_research"]["findings"]
    assert [f["source_id"] for f in findings] == ["S11"] and "quote" not in findings[0]
    assert jobs[2].get("result")["line_research"]["findings"][0]["start"] == 0
    assert jobs[1].get("result")["material"]["reported_sources"][0]["evidence_status"] == "reported_only"
    run = UUID(result["progress"]["writing_run_id"])
    journal = EvaluationJournal(repo, project)
    assert journal.invocation(run, "plan")["status"] == "completed"
    # The fact reviewer resumed with the answer as a retained report whose page is this run's source.
    delivered = [
        json.loads(item["output"])
        for body in models.requests
        if body["metadata"]["podgen_stage"] == "fact-review"
        for item in body["input"]
        if item.get("type") == "function_call_output" and item.get("call_id") == "fact-review_question"
    ]
    assert delivered and delivered[-1]["status"] == "resolved"
    assert delivered[-1]["report_id"].startswith("X") and "S11" in json.dumps(delivered[-1]["sources"])
    assert "Source: https://example.com/article" in delivered[-1]["report_excerpt"]["text"]
