"""Recover an exact paid repair without repeating accepted work."""

from uuid import uuid4, uuid5

import pytest
from pydantic import ValidationError

from podgen.audio.http import HttpReceipt
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.web.contracts import HostedCommandInput
from tests.support.web_worker import saved

from .funding_support import policy, submit
from .queue_support import isolate_queue
from .repair_support import funded_repair as funded_repair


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
def test_repair_retry_only_reissues_a_known_refusal(database, funded_repair, monkeypatch, stage, result):
    from podgen.web import episodes, library
    from podgen.web.jobs.notifications import episode_lanes

    order = funded_repair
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
                    limited.setattr(store.funding, "policy", policy(max_repair_usd="0.75"))
                    with pytest.raises(ContractError, match="funding_limit_exceeded"):
                        reserve(retry=True)
                body, quote = reserve(retry=True)
                assert quote["additional_hold_credits"] == 5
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
                quote_hash=quote["quote_hash"],
                available=lambda *args, **kwargs: False,
            )
            assert replay["status"] == "succeeded"
        assert queue.claim() is None
    with database.read_transaction() as tx:
        wallet = store.funding.balance(tx, store.project)
        assert wallet["held_credits"] == (5 if result == "unknown" else 0)
        assert wallet["total_credits"] == (67 if result == "retry" else 72)
    extra = int(result != "unknown")
    assert len(order.speech.calls) - before[0] == (1 + extra if stage == "speech" else 1)
    assert len(order.recognizer.calls) - before[1] == (
        1 + extra if stage == "recognizer" else int(result == "retry")
    )


def test_started_batch_keeps_its_unsubmitted_finding_and_accepts_reversed_retry(
    database, funded_repair, monkeypatch
):
    order = funded_repair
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
        _, quote = reserve(reversed_order, retry=True)
        assert quote["total_credits"] == 10
        completed = order.worker.execute(queue.claim())
        assert completed["status"] == "succeeded", completed.get("error_code")
        assert len(order.speech.calls) == initial + 2
    with database.read_transaction() as tx:
        balance = order.store.funding.balance(tx, order.store.project)
        assert balance["total_credits"] == 62 and not balance["held_credits"]


def test_old_approval_cannot_authorize_a_retry_even_on_a_new_order(database, funded_repair, monkeypatch):
    from podgen.episodes.production import repair_delivery

    order = funded_repair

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

    def legacy(*args):
        return deliver(*args[:-1], None)

    def stop(*args, **kwargs):
        raise InterruptedError

    with isolate_queue(database):
        with monkeypatch.context() as older:
            older.setattr(repair_delivery, "deliver", legacy)
            older.setattr(repair_delivery.localization, "run", stop)
            reserve()
            assert order.worker.execute(order.queue.claim())["status"] == "interrupted"
        assert (
            order.audio.get(prefix(order.proposal) + ":approval")["approval"]["localization_budget"][
                "max_requests"
            ]
            == 1
        )
        with monkeypatch.context() as refusal:
            refusal.setattr(order.recognizer, "submit", lambda *args: HttpReceipt(429, {}, b"{}", 10))
            reserve()
            result = order.worker.execute(order.queue.claim())
            assert result["error_code"] == "episode_repair_asr_provider_rejected"
        with pytest.raises(Conflict, match="episode_repair_retry_exhausted"):
            reserve(retry=True)
        assert order.queue.claim() is None


def test_missing_recognizer_blocks_new_repair_speech_until_credentials_return(
    database, funded_repair, monkeypatch
):
    order = funded_repair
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
        with database.read_transaction() as tx:
            assert order.store.funding.balance(tx, order.store.project)["available_credits"] == 72
        assert deliver()["status"] == "succeeded"
        assert (len(order.speech.calls), len(order.recognizer.calls)) == (initial[0] + 1, initial[1] + 1)
