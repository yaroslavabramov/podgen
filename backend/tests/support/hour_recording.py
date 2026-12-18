"""New composer episode through four follow-ups, own-plan recording and assembly. No live requests."""

import json
from contextlib import nullcontext

from podgen.runtime.models.contracts import WireReply
from podgen.web.config import LongEpisodeLimits, Preset
from tests.support.dialogue_recording import Studio
from tests.support.exa_production import Exa, reply


class Followups(Exa):
    def submit(self, request, credential):
        assert credential == "fixture" and request["body"]["effort"] == "low"
        self.calls.append(("submit", request["body"]["query"]))
        number = sum(kind == "submit" for kind, _ in self.calls)
        return reply(id=f"agent_{number}", object="agent_run", status="queued")

    def get(self, request, job_id, credential):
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
                            title=job_id,
                            what=f"Finding {job_id}.",
                            significance="A comparison.",
                            url=f"https://example.org/{job_id}",
                        )
                    ],
                    leads=[],
                )
            ),
            costDollars=dict(total=0.025),
            usage={"searches": 2},
        )


class Recording(Studio):
    def __init__(self, followups):
        super().__init__()
        self.followups = followups
        self.selected = [f"X{i}" for i in range(max(1, followups - 1), followups + 1)]

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        turn = int(body["metadata"].get("podgen_source_turn", 0))
        if stage == "plan" and 1 <= turn <= self.followups:
            tool = "request_research"
            args = [dict(question=f"Which record establishes event {turn}?", reason="Check the dates.")]
        elif self.selected and stage == "plan-review-revised" and turn == 1:
            tool = "select_research_result"
            args = [dict(result_id=i, reason="Include this case.") for i in self.selected]
        else:
            return super().submit(body, client_request_id=client_request_id)
        assert any(t.get("name") == tool for t in body["tools"])
        self.requests.append(body)
        output = [
            dict(
                type="function_call",
                name=tool,
                call_id=f"{tool}_{turn}_{i}",
                arguments=json.dumps(arg),
                status="completed",
            )
            for i, arg in enumerate(args)
        ]
        return WireReply(
            json.dumps(
                dict(
                    id=f"resp_{stage}_{turn}",
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=output,
                    usage=dict(input_tokens=100, output_tokens=100),
                )
            ).encode()
        )


def record_hour(web, show_body, episode, *, phase=nullcontext):
    client, _, config, _ = web
    production, runner, hosted, studio, speech, _ = episode
    with phase("http_prepare"):
        offer = LongEpisodeLimits(min_minutes=60, max_research_jobs=5, writing_max_cost_usd="10.00")
        preset = Preset("pair", "Two hosts", production, offer)
        config.presets[preset.id] = preset
        show = client.post(
            "/api/shows", json=dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint)
        ).json()
        body = dict(
            run_id=str(production.run_id),
            show_id=show["id"],
            show_revision=1,
            storyteller_id=next(
                h["id"] for h in preset.public()["default_cast"]["hosts"] if h["role"] == "teller"
            ),
            topic="Which discoveries changed navigation?",
            minutes=60,
            knowledge_cutoff="2026-12-15",
            max_research_jobs=offer.max_research_jobs,
            writing_max_cost_usd=offer.writing_max_cost_usd,
        )
        result = client.post("/api/episodes", json=body)
        assert result.status_code == 201, result.text
    runner.exa_client = exa = Followups()
    for index in range(studio.followups):
        with phase(f"run_{index}"):
            waiting = runner.run(wait=False)
        assert waiting["status"] == "waiting", waiting["progress"].get("error_code")
        assert len(waiting["progress"]["research_jobs"]) == index + 2
    with phase(f"run_{studio.followups}"):
        done = runner.run(wait=False)
    assert done["status"] == "assembled", done["progress"].get("error_code")
    assert len(done["progress"]["writing_runs"]) == 1
    assert len(hosted.calls) == 1
    assert len(set(q for kind, q in exa.calls if kind == "submit")) == studio.followups
    assert [job for kind, job in exa.calls if kind == "get"] == [
        f"agent_{i}" for i in range(1, studio.followups + 1)
    ]

    def first(role):
        request = next(r for r in studio.requests if r["metadata"].get("podgen_recording_role") == role)
        return json.loads(request["input"][0]["content"][0]["text"])

    assert first("record-opening")["show_title"] == show["name"]
    for role in ("record-teller", "record-listener"):
        view = first(role)
        assert view["situation"] == production.hosts.situation
        assert [h["character"] for h in view["hosts"]] == [h.character for h in production.hosts.hosts]
    reports = first("record-teller").get("supplemental_research", [])
    assert {r["result_id"] for r in reports} == set(studio.selected)
    assert all(f"Finding agent_{r['result_id'][1:]}." in r["text"] for r in reports)
    assert "supplemental_research" not in first("record-listener")
    before = len(studio.requests), len(exa.calls), len(speech.calls), len(hosted.calls)
    with phase("completed_resume"):
        assert runner.run(wait=False) == done
    assert before == (len(studio.requests), len(exa.calls), len(speech.calls), len(hosted.calls))
    return done
