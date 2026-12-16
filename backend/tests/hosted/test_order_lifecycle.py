"""One hosted order crosses HTTP, the durable queue, engine, player and acceptance."""

import hashlib
from contextlib import closing
from uuid import UUID, uuid4

import pytest

from podgen.episodes.production import providers
from podgen.persistence.database import query
from podgen.web.jobs import COMMANDS, CONTROL, Queue
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, ScriptRecognizer, Speech
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider

from .browser import client, create_show, episode_body, login, prefix
from .queue_support import isolate_queue


def test_hosted_order_reaches_acceptance_once_as_an_editor(platform, issuer, database, repo, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    report = response(
        "completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])]
    )
    research, models, speech = Provider(response(), report), ResearchProvider(), Speech()
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: models)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    queue = Queue(database, repo.objects, limits=platform.state.config.limits, paid=True)
    worker = Worker(queue)
    with isolate_queue(database), client(platform) as owner, closing(client(platform)) as editor:
        root = prefix(login(owner, issuer))
        member = login(editor, issuer)["account_id"]
        grant = owner.put(f"{root}/members/{member}", json=dict(role="editor", expected_revision=0))
        assert grant.status_code == 200, grant.text
        order = episode_body(create_show(editor, root))
        url = root + "/episodes/start"
        base = root + "/episodes/" + order["run_id"]
        admitted = editor.post(url, json=order)
        assert admitted.status_code == 202, admitted.text
        assert editor.post(url, json=order).json() == admitted.json()
        job = queue.claim(COMMANDS)
        assert job["initiator_id"] == UUID(member)
        assert worker.execute(job) is None
        with database.transaction() as tx:
            query(
                tx,
                """UPDATE web_commands SET available_at=now()
                  WHERE project_id=:p AND command_id=:id AND status='queued'""",
                p=job["project_id"],
                id=job["command_id"],
            )
        poll = queue.claim(CONTROL)
        assert worker.execute(poll) is None
        ready = queue.claim(COMMANDS)
        assert job["command_id"] == poll["command_id"] == ready["command_id"]
        recognizer = ScriptRecognizer(queue.repository(ready), job["project_id"], job["run_id"])
        monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
        result = Worker(queue).execute(ready)
        assert result["status"] == "succeeded", result["error_code"]
        episode = editor.get(base).json()
        assert episode["needs_attention"] and episode["verified_audio"] and not episode["active"]
        assert episode["status"] == "assembled"
        assert [action for action, _ in research.calls] == ["submit", "get"]
        assert models.requests and len(speech.calls) == len(recognizer.calls) == 1

        def forbid(*args, **kwargs):
            pytest.fail("playback, acceptance or request replay repeated provider work")

        for delivery in (models, speech, recognizer, research):
            monkeypatch.setattr(delivery, "submit", forbid)
        monkeypatch.setattr(models, "count", forbid)
        monkeypatch.setattr(research, "get", forbid)
        monkeypatch.setattr("podgen.web.waveform_cache.load", forbid)
        revision = episode["revision"]
        media = editor.get(base + f"/media?revision={revision}").json()
        assert len(media["peaks"]) == 256
        audio_url = base + f"/audio?revision={revision}"
        first = editor.get(audio_url, headers={"Range": "bytes=0-31"})
        assert first.status_code == 206 and first.content.startswith(b"RIFF")
        decision = dict(
            command_id=str(uuid4()), operation="accept", expected_revision=revision, reason="Reviewed."
        )
        response_accepted = editor.post(base + "/commands", json=decision)
        assert response_accepted.status_code == 202, response_accepted.text
        assert worker.execute(queue.claim(CONTROL))["status"] == "succeeded"
        assert editor.post(base + "/commands", json=decision).status_code == 202
        assert editor.post(url, json=order).status_code == 202
        assert queue.claim(CONTROL) is None and queue.claim(COMMANDS) is None
        accepted = owner.get(base).json()
        assert accepted["status"] == "accepted" and not accepted["needs_attention"]
        assert editor.get(audio_url).status_code == 409
        recording = owner.get(base + f"/audio?revision={accepted['revision']}")
        assert recording.status_code == 200 and recording.content[:32] == first.content
        assert hashlib.sha256(recording.content).hexdigest() == media["audio_sha256"]
