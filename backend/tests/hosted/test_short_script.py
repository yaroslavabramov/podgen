"""The host can listen to a shorter cut only after a revision-bound decision."""

import json
from uuid import UUID, uuid4

from podgen.episodes.production import providers
from podgen.episodes.production.journal import ProductionJournal
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.outcome import read_outcome
from podgen.runtime.editorial.turns import request_payload
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, ScriptRecognizer, Speech
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider
from tests.support.delivery import DeliveryDriver

from .browser import client, create_show, episode_body, login, prefix
from .queue_support import isolate_queue


def test_short_solo_is_saved_and_only_the_approved_version_can_run(
    platform, issuer, database, repo, monkeypatch
):
    research = Provider(
        response("completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])])
    )
    models, speech = ResearchProvider(), Speech()
    models.writer.fill_shortfall = False
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: models)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    queue = DeliveryDriver(database, repo.objects, paid=True)
    worker = Worker(queue)
    with isolate_queue(database), client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        order = episode_body(create_show(browser, root), minutes=30)
        assert browser.post(root + "/episodes/start", json=order).status_code == 202
        job = queue.claim()
        native = queue.repository(job)
        project = job["project_id"]
        journal = ProductionJournal(native, project, job["run_id"])
        recognizer = ScriptRecognizer(native, project, job["run_id"])
        monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
        result = worker.execute(job)
        assert result["status"] == "succeeded", result
        assert not speech.calls and not recognizer.calls and queue.claim() is None

        url = root + "/episodes/" + order["run_id"]
        detail = browser.get(url).json()
        assert detail["needs_attention"] and detail["status"] == "needs_attention"
        assert detail["error_code"] == "episode_short_script_confirmation_required"
        shortfall = detail["shortfall"]
        script = browser.get(url + "/script").json()
        assert script["checked"]
        assert shortfall["current_words"] == sum(len(u["text"].split()) for u in script["utterances"])
        assert shortfall["current_words"] < shortfall["minimum_words"] < shortfall["target_words"]
        revisions = [
            request_payload(b)
            for b in models.requests
            if b["metadata"]["podgen_stage"].startswith("revise-")
            and b["metadata"]["podgen_source_turn"] == "0"
        ]
        assert len(revisions) == 2
        assert revisions[0]["revision_tasks"][0]["origin"] == "fact"
        assert revisions[1]["revision_tasks"] == []
        for data in revisions:
            assert data["revision_operation"]["mode"] == "structural"
            assert "duration_context" not in data and "duration" not in data["assignment"]
            assert "accepted_plan" not in data and "shortfall" not in data["revision_operation"]
        assert revisions[0]["revision_operation"]["phase"] == "repair"
        assert "words_missing" not in revisions[0]["revision_operation"]
        expansion = revisions[1]["revision_operation"]
        assert expansion["phase"] == "expand"
        assert expansion["words_missing"] == shortfall["minimum_words"] - shortfall["current_words"]

        # Finishing repairs starts a clean brief within the same revision.
        fresh = [
            b
            for b in models.writer.requests
            if b["metadata"]["podgen_stage"] == "revise-1"
            and b["metadata"]["podgen_source_turn"] != "0"
            and len(b["input"]) == 1
        ]
        assert len(fresh) == 1
        brief = request_payload(fresh[0])
        assert brief["script"] == revisions[1]["script"] != revisions[0]["script"]
        assert brief["revision_operation"]["phase"] == "expand"
        assert brief["revision_operation"]["version"] == 1
        assert brief["revision_operation"]["words_missing"] == expansion["words_missing"]
        assert brief["research_contents"] == revisions[0]["research_contents"]
        correction_inputs = {"review_source_passages", "support", "supplemental_research"}
        assert correction_inputs.isdisjoint(brief)
        assert correction_inputs.isdisjoint(revisions[1])
        assert "revision_tasks" not in brief
        fact_task = revisions[0]["revision_tasks"][0]
        assert (
            brief["edit_history"]
            == revisions[1]["edit_history"]
            == [{key: fact_task[key] for key in ("origin", "problem", "action")}]
        )
        for data in (brief, revisions[1]):
            assert "act_guidance" not in data["editorial_frame"]
        timing_only = next(b for b in models.writer.requests if b["metadata"]["podgen_stage"] == "revise-2")
        assert fresh[0]["instructions"] == timing_only["instructions"]
        tools = {t["name"] for t in fresh[0]["tools"]}
        assert {"search_sources", "read_material", "read_source", "replace_text"} <= tools
        assert "finish_edits" not in tools

        # This provider always tries to submit a short version. Return it once in
        # each round and keep the existing user decision if it still comes back short.
        followups = [
            json.loads(body["input"][-1]["content"][0]["text"])["unfinished_revision"]
            for body in models.writer.requests
            if body["input"][-1].get("role") == "user" and len(body["input"]) > 1
        ]
        assert [item["words_missing"] for item in followups] == [expansion["words_missing"]] * 2
        assert all(item["assignment"] for item in followups)
        for body in models.writer.requests:
            if not body["metadata"]["podgen_stage"].startswith("revise-"):
                continue
            offered = {tool.get("name") for tool in body["tools"]}
            assert {"read_script", "insert_text", "replace_text", "delete_text", "move_text"} <= offered
        writing_id = UUID(journal.read()["progress"]["writing_run_id"])
        outcome = read_outcome(WritingJournal(native, project), writing_id)
        assert outcome["shortfall"] == shortfall
        before = len(research.calls), len(models.requests)
        command = dict(command_id=str(uuid4()), operation="resume", expected_revision=detail["revision"])
        endpoint = url + "/commands"
        assert browser.post(endpoint, json=command).status_code == 409
        command.update(accept_short_script=True)
        assert browser.post(endpoint, json=dict(command, operation="run")).status_code == 422
        assert (
            browser.post(endpoint, json=dict(command, expected_revision=detail["revision"] - 1)).status_code
            == 409
        )
        assert not speech.calls and queue.claim() is None
        assert browser.post(endpoint, json=command).status_code == 202
        assert browser.post(endpoint, json=command).status_code == 202
        assert worker.execute(queue.claim())["status"] == "succeeded"
        finished = browser.get(url).json()
        assert finished["status"] == "assembled" and finished["shortfall"] is None
        assert journal.read()["progress"]["accepted_short_script"]["script_hash"] == outcome["script_hash"]
        assert (len(research.calls), len(models.requests)) == before
        assert len(speech.calls) == len(recognizer.calls) == 1 and queue.claim() is None
