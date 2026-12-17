"""Keep delivery identities stable across interrupted repairs."""

from uuid import uuid4, uuid5

import pytest

from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.local_replacement import processing
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.web.jobs import JobStopped
from tests.support.delivery import DeliveryDriver
from tests.support.web_worker import expire, saved

from .generation_support import offer_for, policy, prepare_episode, submit
from .queue_support import isolate_queue
from .repair_support import reviewed_episode as reviewed_episode


def test_repair_requires_approved_attempt_and_current_finding(database, repo, producer, monkeypatch):
    store, config = offer_for(database, repo, producer, monkeypatch)
    project = store.project
    settings = prepare_episode(store, config)
    journal = ProductionJournal(store.repo, project, config.run_id)
    audio = AudioJournal(store.repo, project, uuid5(config.run_id, "audio-render/2"))
    queue = DeliveryDriver(database, repo.objects, limits=policy(), paid=True)
    audit = str(uuid4())
    assembly = audio.put("assembly", dict(contract="test-assembly/1")).model_dump(mode="json")
    master = dict(kind="assembly", ref=assembly)
    progress = dict(
        assembly_ref=assembly,
        audio_verification=dict(contract="episode-audio-verification/3", final_audit_id=audit, master=master),
    )
    journal.transition(0, progress, "assembled", "assembled")
    first, second = uuid4(), uuid4()

    def claim(candidates):
        submit(store, settings, journal, "repair", candidate_ids=candidates)
        return queue.claim()

    with isolate_queue(database):
        abandoned = claim([first])
        for finding, number in [(first, 2), (second, 1)]:
            proposal = uuid5(config.run_id, f"episode-repair:{audit}:{finding}")
            identity = f"{audio.run_id}:{prefix(proposal)}:attempt:{number}"
            with pytest.raises(JobStopped, match="repair_dispatch_not_authorized"):
                queue.dispatch(None, abandoned, "audio_replacement", identity)
        queue.finish(abandoned, "interrupted", "worker_interrupted")
        for candidates in ([first, second], [first]):
            job = claim(candidates)
            result = audio.put(
                f"master:{job['command_id']}", dict(contract="audio-local-master/1", parent_subject=master)
            )
            master = dict(kind="local_master", ref=result.model_dump(mode="json"))
            proposals = [
                dict(candidate_id=str(candidate), proposal_id=str(uuid4())) for candidate in candidates
            ]
            progress.update(audio_master=master, audio_repairs=dict(audit_id=audit, proposals=proposals))
            queue.finish(job, "succeeded", result=journal.review(progress, "assembled"))


def test_recovery_reuses_existing_repair_receipt(database, reviewed_episode, monkeypatch):
    order = reviewed_episode
    store, candidate, audio = order.store, order.candidate, order.audio
    queue, worker, project = order.queue, order.worker, store.project

    def interrupt_decoding(audio):
        raise InterruptedError("lost worker during local processing of a paid replacement")

    with isolate_queue(database), monkeypatch.context() as stop:
        stop.setattr(processing, "decode", interrupt_decoding)
        submit(store, order.settings, order.journal, "repair", candidate_ids=[candidate])
        interrupted = queue.claim()
        assert worker.execute(interrupted)["status"] == "interrupted"
    attempt = prefix(order.proposal) + ":attempt:1"
    assert audio.get(attempt + ":receipt") and not audio.get(attempt + ":processing:1:result")
    submitted = len(order.speech.calls)
    with isolate_queue(database):
        submit(store, order.settings, order.journal, "repair", candidate_ids=[candidate])
        repair = queue.claim()

        def lose_process(job, status, code, result):
            assert status == "succeeded" and code is None
            raise InterruptedError("crashed after publishing the repaired master")

        with monkeypatch.context() as stop:
            stop.setattr(queue, "finish", lose_process)
            with pytest.raises(InterruptedError, match="crashed after publishing"):
                worker.execute(repair)
        expire(queue, repair)
        queue.recover()
        assert saved(queue, repair)["status"] == "interrupted"
    delivered = order.journal.read()
    assert len(order.speech.calls) == submitted and audio.get(attempt + ":processing:2:result")
    assert delivered["progress"]["audio_master"]["kind"] == "local_master"
    with database.read_transaction() as tx:
        uses = dict(
            query(
                tx,
                """
            SELECT payload->>'contract',count(*) FROM runtime_records
            WHERE project_id=:p AND payload->>'contract' IN (
                'audio-local-replacement-submit-intent/1','audio-local-asr-submit/1')
            GROUP BY 1""",
                p=project,
            ).all()
        )
    assert uses == {"audio-local-replacement-submit-intent/1": 1, "audio-local-asr-submit/1": 1}
