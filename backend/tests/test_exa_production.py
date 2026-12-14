"""Exercise both real research handoffs with offline provider transports."""

import json
from uuid import UUID

from podgen.episodes.production import dossier
from podgen.episodes.production.prepare import prepare
from podgen.research.exa.contents import VERSION, costs
from podgen.research.hosted.export import export
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.transport import Response
from tests.episode_production_support import setup_episode
from tests.source_acquisition_support import ARTICLE
from tests.test_episode_material_continuation import LineModel, ToolHandoffProvider

MAIN = "https://example.com/article"
EXTRA = "https://example.org/clock"


def reply(**value):
    return Response(200, {}, json.dumps(value).encode())


class Exa:
    def __init__(self):
        self.calls = []

    def contents(self, body):
        self.calls.append(("contents", body["urls"]))
        return reply(
            results=[dict(url=url, title="Article", text=ARTICLE) for url in body["urls"]],
            costDollars=dict(total=0.001 * len(body["urls"])),
        )

    def submit(self, request, credential):
        assert credential == "fixture"
        body = request["body"]
        self.calls.append(("submit", body["effort"]))
        assert "Question for plan?" in body["query"] and "source_mode" not in body["query"]
        assert "quote" not in json.dumps(body["outputSchema"])
        return reply(id="agent_run_1", object="agent_run", status="queued")

    def get(self, request, job_id, credential):
        assert credential == "fixture" and job_id == "agent_run_1"
        self.calls.append(("get", job_id))
        return reply(
            id=job_id,
            object="agent_run",
            status="completed",
            request=request["body"],
            output=dict(
                structured=dict(
                    findings=[
                        dict(
                            title="A new case",
                            what="A dated record.",
                            significance="Explains the mechanism.",
                            url=EXTRA,
                        ),
                        dict(
                            title="Comparison",
                            what="The earlier date.",
                            significance="Compares two dates.",
                            url=MAIN,
                        ),
                    ],
                    leads=[],
                )
            ),
            costDollars=dict(total=0.025),
            usage={"searches": 2},
        )


def test_episode_gemini_and_exa_share_contents_and_script_checks_still_use_terra(
    repo, scope, producer, monkeypatch, tmp_path
):
    models = ToolHandoffProvider()
    config, runner, hosted, _, _, fetcher = setup_episode(repo, scope, producer, monkeypatch, models=models)
    config = config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(max_research_jobs=3)))
    )
    runner.exa_client = exa = Exa()
    runner.line_client = terra = LineModel()
    prepared = prepare(repo, scope[0], config)
    assert prepared["progress"]["source_loader"] == VERSION and not exa.calls
    assert prepared["progress"][dossier.KEY] == dossier.CURRENT
    waiting = runner.run(wait=False)
    assert waiting["phase"] == "research_handoff" and waiting["status"] == "waiting"
    assert exa.calls == [("contents", [MAIN]), ("submit", "low")]
    # The planner can commission a lead directly after reading the report.
    early = [r for r in models.requests if r["metadata"]["podgen_stage"] == "plan"][-1]
    calls = {i["name"] for i in early["input"] if i.get("type") == "function_call"}
    assert "read_material" in calls and "search_sources" not in calls
    assert "same turn as independent searches" in early["instructions"]
    done = runner.run(wait=False)
    assert done["status"] == "assembled", done["progress"].get("error_code")
    assert runner.run(wait=False) == done
    assert exa.calls == [
        ("contents", [MAIN]),
        ("submit", "low"),
        ("get", "agent_run_1"),
        ("contents", [EXTRA]),
    ]
    assert not fetcher.calls
    main, child, check = [ResearchJournal(repo, scope[0], UUID(i)) for i in done["progress"]["research_jobs"]]
    assert len(hosted.calls) == 1 and len(terra.bodies) == 2
    assert hosted.calls[0][1][0]["body"]["input"].startswith(dossier.instructions(dossier.CURRENT))
    plans = [r for r in models.requests if r["metadata"]["podgen_stage"] == "plan"]
    assert all("without assigning minutes" in r["instructions"] for r in plans)
    assert "Investigate one specific question" in child.get("manifest")["request"]["body"]["query"]
    assert costs(main) == dict(known_usd=0.001, unpriced_batches=0, batches=1)
    assert check.get("result")["line_research"]["findings"][0]["quote"] == ARTICLE[:60]
    result = child.get("result")
    assert result["cost_usd"] == 0.026 and result["provider_job_id"] == "agent_run_1"
    text = child.bytes("result", result["report_text_blob"]).decode()
    assert "A dated record." in text and "Source S12" in text and "Source S11" in text
    receipts = [
        json.loads(i["output"])
        for body in models.requests
        if body["metadata"]["podgen_stage"] == "plan"
        for i in body["input"]
        if i.get("type") == "function_call_output" and i["call_id"] == "plan_question"
    ]
    assert receipts and receipts[-1]["report_id"] == "X1"
    assert {row["source_id"] for row in receipts[-1]["reported_source_map"]} == {"S11", "S12"}
    export(child, tmp_path / "export")
    assert (tmp_path / "export/contents/contents-0/response.bin").exists()
    assert (tmp_path / "export/report.md").read_text() == text
