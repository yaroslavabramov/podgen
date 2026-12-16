"""Authorization of credit adjustments is offline. The browser has no balance mutation endpoint."""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from podgen.domain.errors import Conflict
from podgen.persistence.database import query
from podgen.treasury_cli import main
from podgen.web.funding import FundingDenied, ledger, treasury

from .funding_support import credit, offer_for, purchase_for, reserve
from .support import sign_in, workspace


def test_operator_commands_serialize_credits_and_keep_immutable_pages(database, repo, monkeypatch, capsys):
    store = workspace(database, repo.objects, sign_in(database))
    project = store.project
    monkeypatch.delenv("PODGEN_DATABASE_URL_FILE", raising=False)
    monkeypatch.setenv("PODGEN_DATABASE_URL", database.engine.url.render_as_string(hide_password=False))

    def call(action, *flags):
        main([action, "--workspace", str(project), *flags])
        return json.loads(capsys.readouterr().out)

    metadata = ["--operator", "ops", "--reason", "Transfer", "--operation-id", str(uuid4())]
    grant = call("credit", "--credits", "75", *metadata)
    assert call("credit", "--credits", "75", *metadata) == grant
    with pytest.raises(SystemExit, match="different_input"):
        call("credit", "--credits", "99", *metadata)
    with pytest.raises(SystemExit, match="insufficient_available"):
        call("debit", "--credits", "99", *metadata[:-1], str(uuid4()))
    with database.transaction() as tx:
        for _ in range(50):
            ledger.adjust(tx, project, uuid4(), "debit", credits=1, operator="ops", reason="Adjustment")
    page = call("balance")
    assert page["total_credits"] == 25 and len(page["entries"]) == 50
    older = call("balance", "--before", str(page["next_before"]))
    assert [row["operation_id"] for row in older["entries"]] == [grant["operation_id"]]
    with pytest.raises(DBAPIError), database.transaction() as tx:
        query(tx, "UPDATE web_credit_entries SET reason='rewrite' WHERE project_id=:p", p=project)


def test_resuming_keeps_the_dispatch_limit_and_needs_evidence_for_lost_charge(
    database, repo, producer, monkeypatch
):
    from podgen.domain.dispatch import bind
    from podgen.research.hosted.contracts import LineResearchProfile
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.research.line.engine import Pass
    from podgen.research.line.errors import Unknown

    store, config = offer_for(database, repo, producer, monkeypatch)
    project, funding = store.project, store.funding
    limits = funding.policy.limits
    limits.max_commands_per_workspace_day = 2
    limits.max_dispatches["line_research_submit"] = 1
    credit(database, project, 100)
    request = purchase_for(store, config)
    journal = ResearchJournal(store.repo, project, uuid4())
    physical_id = f"{journal.run_id}:line:1:0:request"
    action = "line_research_submit"
    with database.transaction() as tx:
        job = reserve(tx, funding, request, funding.quote(tx, request))

    class Lost:
        calls = 0

        def create(self, body):
            self.calls += 1
            raise Unknown("No receipt")

    def check(tx, kind, identity):
        funding.verify(tx, job, kind=kind, identity=identity)

    def recheck(kind, identity):
        with database.transaction() as tx:
            check(tx, kind, identity)

    client = Lost()
    line = Pass(
        journal, LineResearchProfile(), dict(instructions="Research"), 1, [], client, None, lambda: None, 0
    )
    with bind(recheck, commit=check), pytest.raises(FundingDenied, match="research_charge_unresolved"):
        line.exchange(0, [], None)
    assert client.calls == 1
    with database.transaction() as tx:
        expected = Decimal(line.spent) / 1000000
        assert (
            query(
                tx, "SELECT reserved_usd FROM web_provider_dispatches WHERE project_id=:p", p=project
            ).scalar_one()
            == expected
        )
        funding.close(tx, job, "interrupted")
        resume = purchase_for(store, config, "resume", revision=1)
        retry = reserve(tx, funding, resume, funding.quote(tx, resume))
        with pytest.raises(FundingDenied, match="research_charge_unresolved"):
            funding.verify(tx, retry, kind="line_research_unknown", identity=physical_id)
    operation = uuid4()
    proof = dict(
        operator="ops",
        reason="Checked provider invoice",
        action=action,
        physical_id=physical_id,
        usd=Decimal("0.125"),
    )
    with database.transaction() as tx:

        def confirm(admission, op, **edits):
            return treasury.confirm(tx, project, admission, op, **dict(proof, **edits))

        with pytest.raises(Conflict, match="not_confirmable"):
            confirm(job["admission_id"], operation)
        current = retry["admission_id"]
        invoice = confirm(current, operation)
        assert confirm(current, operation) == invoice
        audit = query(
            tx,
            """SELECT details FROM web_security_events
            WHERE project_id=:p AND subject_id=:id AND event_type='supplier_invoice'""",
            p=project,
            id=current,
        ).scalar_one()
        assert audit["confirmation"] == invoice
        assert audit["previous"] == {"outcome": "unknown", "amount_usd": None}
        with pytest.raises(Conflict, match="different_input"):
            confirm(current, operation, usd=Decimal("0.1"))
        with pytest.raises(Conflict, match="not_confirmable"):
            confirm(current, uuid4())
        funding.verify(tx, retry, kind="line_research_unknown", identity=physical_id)
        with pytest.raises(FundingDenied, match="provider_allowance_exceeded"):
            funding.verify(tx, retry, kind=action, identity=f"{uuid4()}:pass:2:request")
        funding.close(tx, retry, "failed")
        assert funding.balance(tx, project)["available_credits"] == 100
        with pytest.raises(Conflict, match="daily_admission_limit"):
            reserve(tx, funding, resume, funding.quote(tx, resume))


@pytest.mark.parametrize("http_status", [429, 503])
def test_failed_research_and_audited_resolution(database, repo, producer, monkeypatch, http_status):
    from podgen.episodes.production import providers
    from podgen.episodes.production.journal import ProductionJournal
    from podgen.research.hosted.transport import Response
    from podgen.web.jobs import Queue
    from podgen.web.worker import Worker
    from tests.hosted_research_support import Provider

    from .funding_support import prepare_episode, submit
    from .queue_support import isolate_queue

    store, config = offer_for(database, repo, producer, monkeypatch)
    project = store.project
    credit(database, project, 28)
    settings = prepare_episode(store, config)
    journal = ProductionJournal(store.repo, project, config.run_id)
    provider = Provider(Response(http_status, {}, b"{}"))
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: provider)
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    metadata = dict(operator="support", reason="No deliverable")
    release_id = uuid4()
    with isolate_queue(database):
        body, quote = submit(store, settings, journal, "run")
        assert quote["total_credits"] == 28
        job = queue.claim()
        admission = job["admission_id"]
        with database.transaction() as tx, pytest.raises(Conflict, match="terminal_job"):
            treasury.release(tx, project, admission, release_id, **metadata)
        assert Worker(queue).execute(job)["status"] == "failed"
    with database.transaction() as tx:
        info = treasury.usage(tx, project, body.command_id)
        [dispatch] = info["dispatches"]
        assert dispatch["action"] == "hosted_research_submit" and dispatch["evidence_id"]
        if http_status == 429:
            assert dispatch["outcome"] == "rejected" and dispatch["amount_usd"] == 0
            assert info["state"] == "released"
        else:
            assert dispatch["outcome"] == "unknown" and dispatch["amount_usd"] is None
            assert info["state"] == "held"
            with pytest.raises(Conflict, match="provider_charges_unresolved"):
                treasury.release(tx, project, admission, release_id, **metadata)
            treasury.confirm(
                tx,
                project,
                admission,
                uuid4(),
                operator="ops",
                reason="Statement checked",
                action=dispatch["action"],
                physical_id=dispatch["physical_id"],
                usd=Decimal("0"),
            )
            assert not treasury.reconcile(tx, project, admission)["unresolved_supplier_costs"]
            release = treasury.release(tx, project, admission, release_id, **metadata)
            assert treasury.release(tx, project, admission, release_id, **metadata) == release
            with pytest.raises(Conflict, match="different_input"):
                treasury.release(tx, project, admission, release_id, **dict(metadata, operator="other"))
        assert store.funding.balance(tx, project)["available_credits"] == 28
        assert len(provider.calls) == 1
