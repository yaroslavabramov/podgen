"""Trace both credit and supplier accounting through the real offline coordinator."""

from uuid import uuid4, uuid5

import pytest

from podgen.domain.errors import Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one, query
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.local_replacement import processing
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.web.funding import execution, ledger, treasury
from podgen.web.jobs import COMMANDS, JobStopped, Queue
from tests.support.web_worker import expire, saved

from .funding_support import credit, offer_for, prepare_episode, submit
from .queue_support import isolate_queue
from .repair_support import funded_repair as funded_repair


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
        # Even a pre-upgrade hold must not capture the same finding on a different master.
        purchase = one(
            tx,
            """SELECT p.*,a.terms FROM web_purchases p JOIN web_spend_admissions a
            USING(project_id,purchase_key) WHERE project_id=:p AND a.admission_id=:id""",
            p=project,
            id=admission,
        )
        assert not execution.delivered(tx, purchase)
        assert treasury.reconcile(tx, project, admission)["state"] == "released"
        with pytest.raises(Conflict, match="release_not_permitted"):
            treasury.release(tx, project, admission, uuid4(), operator="test", reason="Already released")
        wallet = store.funding.balance(tx, project)
        assert wallet["total_credits"] == 15 and wallet["held_credits"] == 0
        assert [r["balance_delta"] for r in wallet["entries"] if r["kind"] == "capture"] == [-5, -10]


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
