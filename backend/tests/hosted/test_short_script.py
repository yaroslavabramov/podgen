"""The host can listen to a shorter cut only after a revision-bound decision."""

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
        repair, brief = revisions
        assert repair["revision_operation"]["mode"] == "targeted"
        assert "duration_context" not in repair and "duration" not in repair["assignment"]
        assert brief["script"] != repair["script"]
        assert brief["revision_operation"] == dict(
            mode="structural",
            phase="expand",
            version=0,
            current_words=shortfall["current_words"],
            target_words=shortfall["target_words"],
        )
        assert brief["research_contents"] == repair["research_contents"]
        assert {"review_source_passages", "support", "supplemental_research"}.isdisjoint(brief)
        assert "act_guidance" not in brief["editorial_frame"]
        fact_task = repair["revision_tasks"][0]
        assert brief["edit_history"] == [{key: fact_task[key] for key in ("origin", "problem", "action")}]
        # The writer may finish short. Do not buy another pass just to pad the result.
        attempts = [b for b in models.writer.requests if b["metadata"]["podgen_stage"].startswith("revise-")]
        assert [b["metadata"]["podgen_stage"] for b in attempts] == ["revise-1", "revise-expand-1"]
        tools = {t["name"] for t in attempts[-1]["tools"]}
        assert {
            "search_sources",
            "read_material",
            "read_source",
            "read_script",
            "insert_text",
            "replace_text",
            "delete_text",
            "move_text",
        } <= tools
        assert "finish_edits" not in tools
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
