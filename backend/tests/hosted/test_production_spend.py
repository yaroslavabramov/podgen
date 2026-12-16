"""Trace both credit and supplier accounting through the real offline coordinator."""

from types import SimpleNamespace
from uuid import UUID, uuid4, uuid5

import pytest
from pydantic import ValidationError

from podgen.audio.http import HttpReceipt
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import providers, review
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.fidelity.processing import revisions
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.local_replacement import processing
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.web.contracts import HostedCommandInput
from podgen.web.funding import Funding, ledger, treasury
from podgen.web.jobs import COMMANDS, JobStopped, Queue
from podgen.web.worker import Worker
from tests.episode_production_support import setup_episode
from tests.support.episode_audio import LongScriptProvider, Recognizer
from tests.support.web_worker import expire, saved

from .funding_support import credit, offer_for, policy, prepare_episode, submit, verified
from .queue_support import isolate_queue
from .support import sign_in, workspace


def test_reconcile_cannot_bill_an_interrupted_repair_for_the_same_finding_on_a_later_master(
    database, repo, producer, monkeypatch
):
    store, config = offer_for(database, repo, producer, monkeypatch)
    project = store.project
    credit(database, project, 30)
    settings = prepare_episode(store, config)
    journal = ProductionJournal(store.repo, project, config.run_id)
    audio = AudioJournal(store.repo, project, uuid5(config.run_id, "audio-render/2"))
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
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

    with database.transaction() as tx:
        admission = abandoned["admission_id"]
        assert treasury.reconcile(tx, project, admission)["state"] == "held"
        treasury.release(tx, project, admission, uuid4(), operator="test", reason="Abandoned before dispatch")
        wallet = store.funding.balance(tx, project)
        assert wallet["total_credits"] == 15 and wallet["held_credits"] == 0
        assert [r["balance_delta"] for r in wallet["entries"] if r["kind"] == "capture"] == [-5, -10]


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
    recognizer = Recognizer(repo, project, runner, config.run_id, misheard=True)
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
    target = next(item for item in report["candidates"] if item["review_route"] == "user_confirmation")
    candidate = UUID(target["candidate_id"])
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
        speech=speech,
        recognizer=recognizer,
        models=models,
    )


def test_offline_production_and_local_repair_charge_their_own_receipts(database, funded_repair, monkeypatch):
    order = funded_repair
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
        _, second = submit(store, order.settings, order.journal, "repair", candidate_ids=[candidate])
        repair = queue.claim()

        def lose_process(job, status, code, result):
            assert status == "succeeded" and code is None
            raise InterruptedError("crashed after publishing the repaired master")

        with monkeypatch.context() as stop:
            stop.setattr(queue, "finish", lose_process)
            with pytest.raises(InterruptedError, match="crashed after publishing"):
                worker.execute(repair)
        expire(queue, repair)
        queue.next_delay({COMMANDS})
        assert saved(queue, repair)["status"] == "interrupted"
    delivered = order.journal.read()
    assert second["total_credits"] == second["already_held_credits"] == 5
    assert len(order.speech.calls) == submitted and audio.get(attempt + ":processing:2:result")
    assert delivered["progress"]["audio_master"]["kind"] == "local_master"
    with database.read_transaction() as tx:
        wallet = store.funding.balance(tx, project)
        assert wallet["held_credits"] == 0 and wallet["available_credits"] == 67
        uses = list(
            query(
                tx,
                """
            SELECT action,outcome,count(*) n,sum(amount_usd) cost FROM web_provider_dispatches
            WHERE project_id=:p GROUP BY action,outcome""",
                p=project,
            ).mappings()
        )
    costs = {(r["action"], r["outcome"]): r["cost"] for r in uses}
    assert costs["hosted_research_submit", "unknown"] is None
    assert costs["exa_contents", "measured"] == 0
    for kind in ("audio_submit", "audio_recognition", "audio_replacement", "audio_localization"):
        assert costs[kind, "estimated"] > 0
    model = [r for r in uses if r["action"] == "model_submit"]
    assert len(model) == 1 and model[0]["n"] == len(order.models.requests)
    assert costs["model_submit", "measured"] > 0
    with database.transaction() as tx:
        assert treasury.reconcile(tx, project, repair["admission_id"]) == dict(
            state="captured", unresolved_supplier_costs=False
        )
        cost = treasury.usage(tx, project, repair["command_id"])
        assert cost["state"] == "captured" and cost["current_admission"] == repair["admission_id"]
        assert {x["action"] for x in cost["dispatches"]} == {"audio_replacement", "audio_localization"}
        [replacement] = [x for x in cost["dispatches"] if x["action"] == "audio_replacement"]
        assert replacement["evidence_id"] == audio.ref(attempt + ":processing:2:result").record_id
        charge = wallet["entries"][0]
        assert charge["kind"] == "capture" and charge["balance_delta"] == -5
        params = dict(operator="support", reason="Unusable repair", reverses=charge["operation_id"])
        operation = uuid4()
        refund = ledger.adjust(tx, project, operation, "refund", **params)
        assert ledger.adjust(tx, project, operation, "refund", **params) == refund
        with pytest.raises(Conflict, match="already_refunded"):
            ledger.adjust(tx, project, uuid4(), "refund", **params)
        with pytest.raises(Conflict, match="different_input"):
            ledger.adjust(tx, project, operation, "refund", **dict(params, reason="Other"))
        assert refund["balance_delta"] == 5
        assert store.funding.balance(tx, project)["available_credits"] == 72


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
        return HttpReceipt(503 if result == "unknown" else 429, {}, b"{}", 12)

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
