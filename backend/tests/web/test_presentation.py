"""Actual activity, readable sources, milestone history and immutable audio views."""

import wave

import numpy as np
import pytest

from podgen.audio.media.waveform import metadata, waveform
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare
from podgen.web import media


def test_historical_attempt_is_stopped_unless_a_runner_holds_it(web):
    client, store, _, config = web
    prepare(store.repo, store.project, config)
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    claimed = journal.claim()
    url = f"/api/episodes/{config.run_id}"
    assert not client.get(url).json()["active"]
    assert not client.get("/api/episodes?category=live").json()["items"]
    assert client.get("/api/episodes?category=stopped").json()["items"]
    with journal.lock():
        assert client.get(url).json()["active"]
        assert client.get("/api/episodes?category=live").json()["items"]
    journal.transition(claimed["epoch"], {"error_code": "internal_failure"}, "writing", "needs_attention")
    assert not client.get("/api/episodes?category=needs").json()["items"]


def test_history_collapses_retries_and_never_leaks_internal_codes(web):
    client, store, _, config = web
    prepare(store.repo, store.project, config)
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    state = journal.claim()
    for phase, status in [
        ("writing", "running"),
        ("writing", "needs_attention"),
        ("writing", "running"),
        ("audio", "running"),
        ("assembled", "assembled"),
    ]:
        journal.transition(state["epoch"], {"error_code": "internal_retry"}, phase, status)
    journal.review({"updated_recording": True}, "assembled")
    events = client.get(f"/api/episodes/{config.run_id}/history").json()
    assert [e["milestone"] for e in events] == ["updated", "recorded", "audio", "writing", "research"]
    assert "internal_retry" not in str(events)


@pytest.mark.parametrize("width", [1, 2, 3, 4])
def test_waveform_decodes_real_signed_pcm_with_bounded_reads(tmp_path, width):
    path = tmp_path / "audio.wav"
    amplitudes = np.repeat(np.array([0, 0.25, 0.5, 1]), 256)
    values = (amplitudes * ((1 << (width * 8 - 1)) - 1)).astype(np.int32)
    if width == 1:
        raw = (values + 128).astype(np.uint8).tobytes()
    elif width == 3:
        raw = b"".join(int(x).to_bytes(3, "little", signed=True) for x in values)
    else:
        raw = values.astype(f"<i{width}").tobytes()
    with wave.open(str(path), "wb") as output:
        output.setparams((1, width, 256, 0, "NONE", "not compressed"))
        output.writeframes(raw)
    result = waveform(path)
    assert result["duration"] == 4
    assert len(result["peaks"]) == 256
    assert result["peaks"][0] == 0
    assert result["peaks"][-1] == 1
    assert result["peaks"][128] == pytest.approx(0.5, abs=0.01)


def test_concurrent_waveform_is_reused_but_never_caches_access(web, repo, scope, monkeypatch):
    import io
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from uuid import uuid4

    from podgen.domain.contracts.common import RuntimeRef
    from podgen.domain.errors import AccessDenied, ContractError
    from podgen.persistence.database import query

    body = io.BytesIO()
    with wave.open(body, "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(b"\x10\x00" * 32000)
    blob = repo.save_blob(scope[0], io.BytesIO(body.getvalue()), "audio/wav")
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(scope[0], ref, dict(audio=blob.model_dump(mode="json")))

    published = {}

    def master(reader, project, row):
        reader.get_runtime(project, ref)
        return (
            None,
            SimpleNamespace(ref=ref),
            dict(
                audio_blob=blob.model_dump(mode="json"),
                source=dict(source=dict(utterances=[])),
                result=published,
            ),
        )

    from podgen.web import content

    _, store, _, config = web
    row = ProductionJournal(repo, store.project, config.run_id).prepare(config)
    monkeypatch.setattr(content, "master", master)

    def forbid(*args, **kwargs):
        pytest.fail("HTTP metadata must not read audio bytes")

    monkeypatch.setattr(repo.objects, "iter_read", forbid)
    with pytest.raises(ContractError, match="master_waveform_unavailable"):
        media.describe(store, config.run_id, row["revision"])
    published["waveform"] = metadata(body.getvalue())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: media.describe(store, config.run_id, row["revision"]), range(4)))
    assert results[0]["peaks"] == published["waveform"]["peaks"]
    assert all(result == results[0] for result in results)
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=scope[0], a=repo.actor_id
        )
    with pytest.raises(AccessDenied):
        media.describe(store, config.run_id, row["revision"])


def test_source_catalog_keeps_titles_publishers_and_canonical_links():
    from types import SimpleNamespace
    from uuid import uuid4

    from podgen.web.sources import sources

    opaque = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/opaque"
    records = [
        dict(
            reported_url=opaque,
            resolved_url="https://r.jina.ai/" + opaque,
            reported_label="amnh.org",
            title="Ole Roemer",
            status="available",
        ),
        dict(
            reported_url="https://example.com/redirect",
            resolved_url="https://example.com/paper",
            title="content",
            status="available",
        ),
        dict(reported_url="https://example.com/paper", title="Duplicate", status="not_acquired"),
        *(
            dict(reported_url=url, title="Invalid", status="not_acquired")
            for url in (
                "javascript:void(0)",
                "data:text/plain,untrusted",
                "file:///private/file",
                "https://user:pass@example.org",
                "https://[",
                "https://example.org:123456",
                "https://example.org\n",
                "https://example.org\\@elsewhere.test",
            )
        ),
    ]
    repo = SimpleNamespace(get_runtime=lambda *_: dict(content=dict(sources=records)))
    row = dict(progress=dict(materials_ref=dict(record_kind="user_input", record_id=str(uuid4()))))
    result = sources(repo, uuid4(), row)["sources"]
    assert len(result) == 2
    assert result[0]["domain"] == "amnh.org" and result[0]["title"] == "Ole Roemer"
    assert result[0]["url"] == opaque
    assert result[1]["title"] == "example.com" and result[1]["status"] == "available"


def test_product_plan_exposes_story_and_omits_internal_review(monkeypatch):
    from podgen.web import editorial

    retained = dict(
        candidate=dict(
            plan=dict(
                main_question="Why?",
                acts=[
                    dict(
                        title="An unexpected result",
                        listener_question="What happened?",
                        intended_change_in_understanding="INTERNAL editorial instructions with S13",
                    )
                ],
                ending=dict(answer_to_deliver="The answer", last_moment="INTERNAL direction"),
            )
        ),
        review=dict(
            decision="accept",
            duration_note="INTERNAL length assessment",
            strengths=[dict(note="INTERNAL reviewer note")],
        ),
    )
    monkeypatch.setattr(editorial, "plan", lambda *_: retained)
    value = editorial.plan_view(None, None, dict(configuration=dict(speaker_label="Host")))
    assert value["acts"][0]["description"] == "What happened?"
    assert value["ending"] == "The answer"
    assert value["checked"] and "INTERNAL" not in str(value)


def test_accepted_episode_does_not_require_attention_after_lost_command_receipt(web):
    from uuid import uuid4

    from podgen.persistence.database import query

    client, store, _, config = web
    prepare(store.repo, store.project, config)
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    state = journal.claim()
    journal.transition(state["epoch"], {}, "assembled", "assembled")
    command = store.enqueue(uuid4(), config.run_id, "accept", {})
    journal.review({}, "accepted")
    # The acceptance committed but the worker's response/receipt was interrupted.
    with store.repo.database.transaction() as tx:
        query(
            tx,
            "UPDATE web_commands SET status='interrupted' WHERE project_id=:p AND command_id=:id",
            p=store.project,
            id=command["command_id"],
        )
    assert client.get(f"/api/episodes/{config.run_id}").json()["status"] == "accepted"
    assert not client.get("/api/episodes?category=needs").json()["items"]
