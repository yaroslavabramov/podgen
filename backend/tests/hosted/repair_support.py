"""Run a paid order with synthetic provider replies and two reviewable findings."""

from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID, uuid5

import pytest

from podgen.episodes.production import providers, review
from podgen.runtime.evaluation.audio.fidelity.processing import revisions
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.web.funding import Funding
from podgen.web.jobs import Queue
from podgen.web.worker import Worker
from tests.episode_production_support import setup_episode
from tests.support.episode_audio import LongScriptProvider, Recognizer
from tests.support.web_worker import saved

from .funding_support import credit, policy, prepare_episode, submit, verified
from .queue_support import isolate_queue
from .support import sign_in, workspace


class TwoFindings(Recognizer):
    """Mishear both occurrences in the verification retake, one in each sentence."""

    def submit(self, request, body, credential):
        receipt = super().submit(request, body, credential)
        if len(self.calls) == 2:
            return replace(receipt, body=receipt.body.replace(b"chronology", b"calendar"))
        return receipt


@pytest.fixture
def funded_repair(database, repo, producer, monkeypatch):
    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    repo, project = store.repo, store.project
    credit(database, project, 100)
    config, runner, hosted, _, speech, _ = setup_episode(
        repo, (project, None), producer, monkeypatch, enable_browser=False
    )
    settings = verified(config, monkeypatch).settings.model_copy(update=dict(audio_max_part_characters=256))
    config = config.model_copy(update=dict(target_seconds=840, settings=settings))
    models = LongScriptProvider()
    recognizer = TwoFindings(repo, project, runner, config.run_id, misheard=True)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: hosted)
    monkeypatch.setattr(providers, "model_provider", lambda _: models)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
    workspace_settings = prepare_episode(store, config)
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    worker = Worker(queue)

    with isolate_queue(database):
        _, first = submit(store, workspace_settings, runner.journal, "run")
        initial = queue.claim()
        worker.execute(initial)
        assert saved(queue, initial)["status"] == "succeeded"
    row = runner.journal.read()
    assert first["total_credits"] == 28
    assert row["status"] == "assembled" and len(hosted.calls) == 1
    with database.read_transaction() as tx:
        assert store.funding.balance(tx, project)["available_credits"] == 72
    _, audio, verification, _ = review.context(repo, project, row)
    audit = UUID(verification["final_audit_id"])
    report = revisions(audio, audit)[-1]["result"]["report"]
    candidates = [
        UUID(item["candidate_id"])
        for item in report["candidates"]
        if item["review_route"] == "user_confirmation"
    ]
    candidate = candidates[0]
    proposal = uuid5(config.run_id, f"episode-repair:{audit}:{candidate}")
    recognizer.spliced = lambda: audio.get(prefix(proposal) + ":proposal")["payload"]

    return SimpleNamespace(
        store=store,
        settings=workspace_settings,
        journal=runner.journal,
        queue=queue,
        worker=worker,
        audio=audio,
        proposal=proposal,
        candidate=candidate,
        candidates=candidates,
        audit=audit,
        speech=speech,
        recognizer=recognizer,
        models=models,
    )
