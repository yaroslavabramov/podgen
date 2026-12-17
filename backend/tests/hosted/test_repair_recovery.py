"""Recover an exact paid repair without repeating accepted work."""

from uuid import uuid4, uuid5

import pytest
from pydantic import ValidationError

from podgen.audio.http import HttpReceipt
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.recording.local_replacement.contracts import prefix
from podgen.web.contracts import HostedCommandInput
from tests.support.web_worker import saved

from .generation_support import submit
from .queue_support import isolate_queue
from .repair_support import reviewed_episode as reviewed_episode


def test_repair_retry_requires_explicit_consent_for_this_operation():
    command = dict(command_id=uuid4(), operation="repair", expected_revision=3, candidate_ids=[uuid4()])
    assert not HostedCommandInput(**command).retry_repair
    retry = dict(command, retry_repair=True)
    assert HostedCommandInput(**retry, reason="Retry the refused request").retry_repair
    for change in (
        {},
        dict(reason=" "),
        dict(reason="Retry", operation="resume"),
        dict(reason="Retry", retry_repair="true"),
    ):
        with pytest.raises(ValidationError):
            HostedCommandInput(**dict(retry, **change))


@pytest.mark.parametrize("stage", ["speech", "recognizer"])
@pytest.mark.parametrize("result", ["retry", "unknown", "exhausted"])
def test_repair_retry_only_reissues_a_known_refusal(database, reviewed_episode, monkeypatch, stage, result):
    from podgen.web import episodes, library
    from podgen.web.jobs.availability import episode_lanes

    order = reviewed_episode
    store, queue, journal = order.store, order.queue, order.journal
    candidates = [order.candidate]
    before = (len(order.speech.calls), len(order.recognizer.calls))

    def reserve(*, retry=False, selected=candidates):
        return submit(
            store,
            order.settings,
            journal,
            "repair",
            candidate_ids=selected,
            retry_repair=retry,
            reason="Confirm refused step" if retry else "Wrong word",
        )

    def execute():
        job = queue.claim()
        order.worker.execute(job)
        return saved(queue, job)

    def refused(*args):
        getattr(order, stage).calls.append(args[0])
        status = 402 if stage == "recognizer" else 429
        return HttpReceipt(503 if result == "unknown" else status, {}, b"{}", 12)

    with isolate_queue(database):
        with pytest.raises(Conflict, match="retry_unavailable"):
            reserve(retry=True)
        with monkeypatch.context() as decline:
            decline.setattr(getattr(order, stage), "submit", refused)
            reserve()
            first = execute()
            assert first["status"] == "failed"
            suffix = "outcome_unknown" if result == "unknown" else "provider_rejected"
            assert first["error_code"].endswith(suffix)
            assert journal.read()["status"] == "assembled"
            with database.read_transaction() as tx:
                [detail] = library.page(
                    tx,
                    store.project,
                    store.repo.actor_id,
                    identity=journal.run_id,
                    limit=1,
                    lanes=episode_lanes(store),
                )
                assert detail["command_candidate_ids"] == [str(order.candidate)]
            with pytest.raises(Conflict, match="original_selection"):
                reserve(selected=[order.candidate, uuid4()])
            if result == "unknown":
                with pytest.raises(Conflict, match="outcome_unknown"):
                    reserve(retry=True)
            else:
                with pytest.raises(Conflict, match="retry_required"):
                    reserve()
                with monkeypatch.context() as limited:
                    limited.setattr(order.settings.limits, "max_repair_usd", "0.75")
                    with pytest.raises(ContractError, match="generation_limit_exceeded"):
                        reserve(retry=True)
                body = reserve(retry=True)
                if result == "exhausted":
                    assert execute()["error_code"].endswith("provider_rejected")
                    with pytest.raises(Conflict, match="retry_exhausted"):
                        reserve(retry=True)
        if result == "retry":
            assert execute()["status"] == "succeeded"
            assert journal.read()["progress"]["audio_master"]["kind"] == "local_master"
            replay = episodes.submit_command(
                store,
                order.settings,
                journal.run_id,
                body,
                available=lambda *args, **kwargs: False,
            )
            assert replay["status"] == "succeeded"
        assert queue.claim() is None
    extra = int(result != "unknown")
    assert len(order.speech.calls) - before[0] == (1 + extra if stage == "speech" else 1)
    assert len(order.recognizer.calls) - before[1] == (
        1 + extra if stage == "recognizer" else int(result == "retry")
    )


def test_started_batch_keeps_its_unsubmitted_finding_and_accepts_reversed_retry(
    database, reviewed_episode, monkeypatch
):
    order = reviewed_episode
    queue = order.queue
    first, second = order.candidates
    initial = len(order.speech.calls)
    seen = []

    def refuse(request, credential):
        seen.append(request)
        return HttpReceipt(429, {}, b"{}", 10)

    def reserve(selected, retry=False):
        return submit(
            order.store,
            order.settings,
            order.journal,
            "repair",
            candidate_ids=selected,
            reason="Confirm findings",
            retry_repair=retry,
        )

    with isolate_queue(database):
        with monkeypatch.context() as deny:
            deny.setattr(order.speech, "submit", refuse)
            reserve([first, second])
            result = order.worker.execute(queue.claim())
            assert result["error_code"] == "episode_repair_provider_rejected", result["error_code"]
        assert len(seen) == 1
        for selection in ([first], [second], [second, uuid4()]):
            with pytest.raises(Conflict, match="repair_requires_original_selection"):
                reserve(selection)
        reversed_order = [second, first]
        proposals = iter(
            uuid5(order.journal.run_id, f"episode-repair:{order.audit}:{candidate}")
            for candidate in reversed_order
        )
        order.recognizer.spliced = lambda: order.audio.get(prefix(next(proposals)) + ":proposal")["payload"]
        reserve(reversed_order, retry=True)
        completed = order.worker.execute(queue.claim())
        assert completed["status"] == "succeeded", completed.get("error_code")
        assert len(order.speech.calls) == initial + 2


def test_new_order_cannot_exceed_approved_localization_amount(database, reviewed_episode, monkeypatch):
    from podgen.episodes.production import repair_delivery

    order = reviewed_episode

    def reserve(retry=False):
        return submit(
            order.store,
            order.settings,
            order.journal,
            "repair",
            candidate_ids=[order.candidate],
            reason="Confirm findings",
            retry_repair=retry,
        )

    deliver = repair_delivery.deliver

    def single_reservation(*args):
        return deliver(*args[:-1], None)

    def stop(*args, **kwargs):
        raise InterruptedError

    with isolate_queue(database):
        with monkeypatch.context() as older:
            older.setattr(repair_delivery, "deliver", single_reservation)
            older.setattr(repair_delivery.localization, "run", stop)
            reserve()
            assert order.worker.execute(order.queue.claim())["status"] == "interrupted"
        budget = order.audio.get(prefix(order.proposal) + ":approval")["approval"]["localization_budget"]
        assert budget["max_cost_usd"] == budget["reservation_per_request_usd"]
        with monkeypatch.context() as refusal:
            refusal.setattr(order.recognizer, "submit", lambda *args: HttpReceipt(429, {}, b"{}", 10))
            reserve()
            result = order.worker.execute(order.queue.claim())
            assert result["error_code"] == "episode_repair_asr_provider_rejected"
        with pytest.raises(Conflict, match="episode_repair_retry_exhausted"):
            reserve(retry=True)
        assert order.queue.claim() is None


def test_missing_recognizer_blocks_new_repair_speech_until_credentials_return(
    database, reviewed_episode, monkeypatch
):
    order = reviewed_episode
    queue = order.queue
    initial = len(order.speech.calls), len(order.recognizer.calls)

    def deliver():
        submit(order.store, order.settings, order.journal, "repair", candidate_ids=[order.candidate])
        job = queue.claim()
        order.worker.execute(job)
        return saved(queue, job)

    with isolate_queue(database):
        with monkeypatch.context() as offline:
            offline.delenv("FISH_API_KEY")
            stopped = deliver()
        assert (len(order.speech.calls), len(order.recognizer.calls)) == initial
        assert stopped["error_code"] == "episode_repair_asr_credential_missing"
        assert deliver()["status"] == "succeeded"
        assert (len(order.speech.calls), len(order.recognizer.calls)) == (initial[0] + 1, initial[1] + 1)
