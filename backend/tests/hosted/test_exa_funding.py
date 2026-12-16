"""Settle one Exa submission independently of report processing and page batches."""

from decimal import Decimal
from uuid import uuid4

import pytest

from podgen.domain.dispatch import bind, publishing
from podgen.domain.errors import ContractError
from podgen.persistence.database import query
from podgen.research.exa.agent import INSTRUCTIONS, Agent
from podgen.research.hosted.contracts import Approval, ExaProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import advance, prepare
from podgen.web.funding import receipts, treasury
from tests.hosted_research_support import Provider
from tests.support.exa_production import reply

from .funding_support import credit, offer_for, purchase_for, reserve


@pytest.fixture
def funded(database, repo, producer, monkeypatch):
    store, config = offer_for(database, repo, producer, monkeypatch)
    funding = store.funding
    credit(database, store.project, 28)
    order = purchase_for(store, config)
    with database.transaction() as tx:
        job = reserve(tx, funding, order, funding.quote(tx, order))

    def enforce(tx, kind, identity):
        funding.verify(tx, job, kind=kind, identity=identity)

    with bind(lambda *_: None, commit=enforce):
        yield ResearchJournal(store.repo, store.project, uuid4()), funding, order, job


def dispatch(tx, project):
    [entry] = query(tx, "SELECT * FROM web_provider_dispatches WHERE project_id=:p", p=project).mappings()
    return entry


@pytest.mark.parametrize("case", ["immediate", "poll", "invoice", "mismatch"])
def test_terminal_fee_survives_failed_report_and_reconciliation(database, funded, case):
    journal, funding, order, job = funded
    project = journal.project
    config = ResearchConfig(
        run_id=journal.run_id,
        instructions=INSTRUCTIONS,
        assignment=dict(user_request="Date?", output_language="en", scope=dict(source_mode="open_web")),
        profile=ExaProfile(),
    )
    request = prepare(journal, config)["request"]["body"]
    identity = dict(id="agent_1", object="agent_run")
    responses = [] if case == "immediate" else [reply(**identity, status="queued")]
    responses.append(
        reply(
            **identity,
            status="completed",
            request=dict(request, effort="wrong") if case == "mismatch" else request,
            costDollars=dict(total=0.37),
            output={},
        )
    )
    provider = Provider(*responses)

    def run():
        return advance(
            journal,
            None,
            exa_factory=lambda *_: Agent(provider, None),
            approval_if_missing=lambda h: Approval(
                request_hash=h, reason="Offline test", accepts_variable_provider_cost=True
            ),
        )

    if case != "immediate":
        assert run()["state"] == "in_progress"
        with database.transaction() as tx:
            funding.close(tx, job, "interrupted")
            assert dispatch(tx, project)["outcome"] == "unknown"
            if case == "invoice":
                treasury.confirm(
                    tx,
                    project,
                    job["admission_id"],
                    uuid4(),
                    operator="ops",
                    reason="Supplier statement",
                    action="hosted_research_submit",
                    physical_id=str(journal.run_id),
                    usd=Decimal("0.31"),
                )
    error = "exa_agent_response_mismatch" if case == "mismatch" else "invalid_exa_structured_output"
    with pytest.raises(ContractError, match=error):
        run()
    assert len(provider.calls) == len(responses) and journal.get("result") is None
    with database.transaction() as tx:
        funding.close(tx, job, "failed")
        assert receipts.reconcile(tx, project, order.key).unpriced == (case == "mismatch")
        row = dispatch(tx, project)
        assert funding.balance(tx, project)["held_credits"] == (28 if case == "mismatch" else 0)
        if case == "mismatch":
            assert row["outcome"] == "unknown" and row["amount_usd"] is None
        elif case == "invoice":
            assert row["outcome"] == "confirmed" and row["amount_usd"] == Decimal("0.31")
        else:
            assert row["outcome"] == "measured" and row["amount_usd"] == Decimal("0.37")
            assert row["evidence_id"] == journal.ref("agent-fee").record_id


def test_legacy_report_excludes_separately_billed_pages(database, funded):
    journal, funding, _, job = funded
    with publishing("hosted_research_submit", str(journal.run_id)):
        journal.put("exchange:1:intent", dict(operation="submit"))
    ref = journal.put(
        "result", dict(cost_usd=0.42, usage=dict(agent_usd=0.37, contents=dict(known_usd=0.05)))
    )
    with database.transaction() as tx:
        funding.close(tx, job, "failed")
        row = dispatch(tx, journal.project)
        assert row["amount_usd"] == Decimal("0.37") and row["evidence_id"] == ref.record_id
