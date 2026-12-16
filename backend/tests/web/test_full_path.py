"""One real coordinator and archive path; every provider transport is an offline fixture."""

from uuid import UUID, uuid4, uuid5

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from podgen.episodes.production import providers
from podgen.episodes.production.contracts import AudioVerification
from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix as proposal_prefix
from podgen.web.app import create_app
from podgen.web.config import WebConfig
from podgen.web.jobs import CONTROL
from podgen.web.worker import Worker
from tests.episode_production_support import ScriptRecognizer, setup_episode
from tests.support.episode_audio import LongScriptProvider, Recognizer
from tests.support.web_worker import local_queue


@pytest.mark.parametrize("repair", [False, True])
def test_native_episode_is_read_played_accepted_and_downloaded_through_http(
    repo, scope, producer, monkeypatch, repair
):
    config, runner, research, model, speech, fetcher = setup_episode(repo, scope, producer, monkeypatch)
    config = config.model_copy(
        update={
            "settings": config.settings.model_copy(
                update={
                    "audio_verification": AudioVerification(
                        price=dict(
                            usd_per_audio_minute="0.006",
                            source_url="https://example.com/fixture",
                            checked_at="2026-12-01",
                        )
                    )
                }
            )
        }
    )
    monkeypatch.setenv("FISH_API_KEY", "fixture")
    if repair:
        config = config.model_copy(
            update={"settings": config.settings.model_copy(update={"audio_max_part_characters": 256})}
        )
        model = LongScriptProvider()
        runner.writer.provider_factory = lambda _: model
    recognizer = (
        Recognizer(repo, scope[0], runner, config.run_id, misheard=True)
        if repair
        else ScriptRecognizer(repo, scope[0], config.run_id)
    )
    runner.recognition_transport = recognizer
    prepare(repo, scope[0], config)
    result = runner.run()
    assert result["status"] == "assembled"
    calls = (len(research.calls), len(model.requests), len(speech.calls), len(recognizer.calls))
    app = create_app(
        WebConfig("unused", scope[0], repo.actor_id, repo.objects.root, enable_paid_actions=repair),
        repository=repo,
        available=lambda *a, **kwargs: True,
    )
    with TestClient(app) as client:
        queue = local_queue(app.state.store, paid=repair)
        worker = Worker(queue)
        client.headers["X-Podgen-CSRF"] = client.get("/api/session").json()["csrf_token"]
        base = f"/api/episodes/{config.run_id}"
        episode = client.get(base).json()
        assert episode["verified_audio"]
        editorial = client.get(base + "/editorial")
        assert editorial.status_code == 200, editorial.text
        assert editorial.json()["plan"]["review"] and editorial.json()["script"]["utterances"]
        for endpoint in ("plan", "script"):
            response = client.get(base + "/" + endpoint)
            assert response.status_code == 200 and response.json()
        from podgen.web import waveform_cache

        def cold_read(*args):
            pytest.fail("a new master must include the waveform before the first player request")

        with monkeypatch.context() as check:
            check.setattr(waveform_cache, "load", cold_read)
            media_response = client.get(base + f"/media?revision={episode['revision']}")
            assert media_response.status_code == 200, media_response.text
            descriptor = media_response.json()
            assert len(descriptor["peaks"]) == 256 and descriptor["duration"] > 0
            assert descriptor["utterances"]
            assert client.get(base + f"/media?revision={episode['revision']}").json() == descriptor
        found = client.get(base + "/findings")
        assert found.status_code == 200, found.text
        assert found.json()["can_repair"]
        by_id = {u["utterance_id"]: u for u in descriptor["utterances"]}
        for finding in found.json()["candidates"]:
            for span in finding["script_spans"]:
                text = by_id[span["utterance_id"]]["text"]
                assert 0 <= span["char_start"] <= span["char_end"] <= len(text)
                if finding["expected"]:
                    assert text[span["char_start"] : span["char_end"]]

        assert client.get(base + "/sources").json()["sources"]
        statements = []

        def record(conn, cursor, statement, parameters, context, many):
            statements.append(statement)

        original_read = repo.objects.read

        def no_full_audio_read(project, blob):
            assert blob.media_type != "audio/wav", "Range playback must not read the complete WAV"
            return original_read(project, blob)

        monkeypatch.setattr(repo.objects, "read", no_full_audio_read)
        event.listen(repo.database.engine, "before_cursor_execute", record)
        audio = client.get(base + f"/audio?revision={episode['revision']}", headers={"Range": "bytes=0-43"})
        event.remove(repo.database.engine, "before_cursor_execute", record)
        assert (
            len(statements) <= 60
        )  # One authorized operation, not separate dependency walks per journal.get.
        assert audio.status_code == 206 and audio.content[:4] == b"RIFF"
        monkeypatch.setattr(repo.objects, "read", original_read)
        if repair:
            candidates = [c for c in found.json()["candidates"] if c["route"] == "user_confirmation"]
            assert [c["expected"] for c in candidates] == ["chronology"]
            candidate = UUID(candidates[0]["id"])
            audio_journal = AudioJournal(repo, scope[0], uuid5(config.run_id, "audio-render/2"))
            audit_id = result["progress"]["audio_verification"]["final_audit_id"]
            proposal_id = uuid5(config.run_id, f"episode-repair:{audit_id}:{candidate}")
            recognizer.spliced = lambda: audio_journal.get(proposal_prefix(proposal_id) + ":proposal")[
                "payload"
            ]
            monkeypatch.setattr(providers, "audio_transport", lambda: speech)
            monkeypatch.setattr(providers, "recognition_transport", lambda settings: recognizer)
            request = dict(
                command_id=str(uuid4()),
                operation="repair",
                expected_revision=episode["revision"],
                reason="Confirmed the recorded discrepancy.",
                candidate_ids=[str(candidate)],
            )
            assert client.post(base + "/commands", json=request).status_code == 202
            assert not client.get("/api/episodes?category=needs").json()["items"]
            live = client.get("/api/episodes?category=live").json()["items"]
            assert len(live) == 1 and live[0]["active"] and not live[0]["needs_attention"]
            job = queue.claim()
            synthesized = len(speech.calls)
            assert worker.execute(job)["status"] == "succeeded"
            assert len(speech.calls) == synthesized + 1
            assert client.post(base + "/commands", json=request).status_code == 202
            assert queue.claim() is None
            current = client.get(base + "/findings").json()
            assert not current["matches_current_master"]
            assert not current["can_repair"] and current["repairs"][0]["target_check"]["heard_as_written"]
            episode = client.get(base).json()
            new_media = client.get(base + f"/media?revision={episode['revision']}").json()
            assert current["repair_master_sha256"] == new_media["audio_sha256"]
            assert current["can_repair_new_takes"]
            assert (
                0
                <= current["repairs"][0]["start_seconds"]
                < current["repairs"][0]["end_seconds"]
                <= new_media["duration"]
            )
            # Human rejects a new take: retry the exact replacement group on this master.
            from podgen.episodes.production.journal import ProductionJournal

            master = ProductionJournal(repo, scope[0], config.run_id).read()["progress"]["audio_master"]
            next_id = uuid5(config.run_id, f"episode-repair-retry/1:{master['ref']['record_id']}:{candidate}")
            recognizer.spliced = lambda: audio_journal.get(proposal_prefix(next_id) + ":proposal")["payload"]
            retry_request = dict(request, command_id=str(uuid4()), expected_revision=episode["revision"])
            assert client.post(base + "/commands", json=retry_request).status_code == 202
            retry_job = queue.claim()
            synthesized = len(speech.calls)
            assert worker.execute(retry_job)["status"] == "succeeded"
            assert len(speech.calls) == synthesized + 1
            assert client.post(base + "/commands", json=retry_request).status_code == 202
            assert queue.claim() is None
            latest = client.get(base + "/findings").json()
            assert latest["repair_master_id"] != current["repair_master_id"]
            assert latest["repairs"][0]["proposal_id"] != current["repairs"][0]["proposal_id"]
            assert worker.execute(retry_job) is None  # Late duplicate delivery has lost its lease.
            assert len(speech.calls) == synthesized + 1
            assert latest["repairs"][0]["candidate_id"] == str(candidate)
            episode = client.get(base).json()
            calls = (len(research.calls), len(model.requests), len(speech.calls), len(recognizer.calls))

        response = client.post(
            base + "/commands",
            json=dict(
                command_id=str(uuid4()),
                operation="accept",
                expected_revision=episode["revision"],
                reason="The offline fixture was checked.",
                candidate_ids=[],
            ),
        )
        assert response.status_code == 202, response.text
        job = queue.claim(CONTROL)
        assert worker.execute(job)["status"] == "succeeded"
        accepted = client.get(base).json()
        assert accepted["status"] == "accepted"
        script = client.get(base + f"/download/script?revision={accepted['revision']}")
        assert (
            script.status_code == 200 and editorial.json()["script"]["utterances"][-1]["text"] in script.text
        )
        assert client.get(base + f"/download/acceptance?revision={accepted['revision']}").json()["reason"]
        assert client.get(base + f"/audio?revision={episode['revision']}").status_code == 409
    assert calls == (len(research.calls), len(model.requests), len(speech.calls), len(recognizer.calls))
