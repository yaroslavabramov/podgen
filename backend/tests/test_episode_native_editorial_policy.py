"""Full production episodes with fixture transports and real persisted checks."""

import json
from uuid import UUID

import pytest

from podgen.domain import cost_budget
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import budget_recovery
from podgen.episodes.production.editorial_recovery import authorize
from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation import episode_editorial_policy
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reading_outcome import audit_outcome
from podgen.runtime.evaluation.request_payload import request_payload
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE, effective_cost_limit
from podgen.runtime.models.contracts import WireReply
from tests.episode_production_support import setup_episode
from tests.hosted_research_support import Provider
from tests.reading_audit_cases import report
from tests.source_acquisition_support import ARTICLE, document
from tests.support.episode_editorial_recovery import UnresolvedProvider
from tests.support.episode_material_continuation import QUESTION, MaterialProvider, completed
from tests.support.episode_terminal_cut import rewrite_reply
from tests.support.run_cost_budget_runtime import expected_cost, spent

EARLIER = "The same effect had been observed in an earlier trial."
ADDED = "Они впервые увидели эффект."
LAST_STAGES = ["revise-3", "reader-review-3", "fact-review-3"]


def payload(body):
    return request_payload(dict(body, input=[next(x for x in body["input"] if x.get("role") == "user")]))


class LocalRepairProvider(UnresolvedProvider):
    def __init__(self, refusal=None):
        super().__init__()
        self.refusal = refusal
        self.counts = []

    def count(self, body):
        marker = body["model"] == "claude-opus-5-5" and any(
            row.get("text") == "впервые"
            for row in payload(body).get("revision_operation", {}).get("targets", [])
        )
        self.counts.append(marker)
        return WireReply(b'{"input_tokens":120000}' if marker else b'{"input_tokens":100}')

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        if stage not in ("revise-2", "fact-review-2", *LAST_STAGES):
            return reply
        envelope = json.loads(reply.body)
        value = json.loads(envelope["output"][0]["content"][0]["text"])
        if stage == "revise-2":
            value["result"]["edits"][0]["text"] += " " + ADDED
            value = value["result"]
        elif stage == "fact-review-2":
            data = payload(body)
            evidence = data["audit_context"]["previous_evidence"]
            assert any(EARLIER in str(row) for row in evidence)
            anchor = dict(utterance_index=0, quote="впервые")
            value["findings"][0].update(
                anchors=[anchor],
                observation="The added claim of priority contradicts the earlier trial.",
                requested_change="Remove the unsupported claim of priority.",
            )
            value["revision_scope"]["anchors"] = [anchor]
            if self.refusal == "scope":
                value["revision_scope"]["scale"] = "whole_episode"
            value["late_findings"][0]["reason_kind"] = "introduced_or_regression"
        elif stage == "revise-3":
            data = payload(body)
            operation = data["revision_operation"]
            assert operation["mode"] == "targeted" and operation["script_version"] == 2
            target = next(row for row in operation["targets"] if row.get("text") == "впервые")
            value = (
                dict(material_request=QUESTION)
                if self.refusal == "author"
                else dict(
                    edits=[dict(operation="delete", target_id=target["target_id"])], composition_update=None
                )
            )
        elif stage == "reader-review-3" and self.refusal == "reader":
            data = payload(body)
            script = dict(
                utterances=[
                    {k: v for k, v in row.items() if k != "index"} for row in data["script"]["utterances"]
                ]
            )
            value = report(script, context=data["audit_context"], required=True)
        else:
            assert "впервые" not in str(payload(body)["script"])
        return rewrite_reply(body, envelope, value)


def setup_local_repair(repo, scope, producer, monkeypatch, *, refusal=None, limit=None):
    model = LocalRepairProvider(refusal)
    config, runner, hosted, _, speech, fetcher = setup_episode(
        repo, scope, producer, monkeypatch, models=model
    )
    if limit is not None:
        config = with_limit(config, limit)
    fetcher.documents["https://example.com/article"] = document(EARLIER + " " + ARTICLE)
    prepare(repo, scope[0], config)
    return runner, hosted, model, speech, fetcher


@pytest.mark.parametrize(
    "refusal,code,final_stages",
    [
        (None, None, LAST_STAGES),
        ("author", episode_editorial_policy.LOCAL_REPAIR_REQUIRES_MATERIAL, LAST_STAGES[:1]),
        ("reader", episode_editorial_policy.LOCAL_REPAIR_EXHAUSTED, LAST_STAGES),
        ("scope", "independent_review_revision_limit_exhausted", []),
    ],
)
def test_native_local_repair_stays_in_one_episode_run(
    repo, scope, producer, monkeypatch, refusal, code, final_stages
):
    runner, hosted, model, speech, fetcher = setup_local_repair(
        repo, scope, producer, monkeypatch, refusal=refusal
    )
    if refusal is None:
        row = runner.run()
        assert row["status"] == "assembled"
    else:
        with pytest.raises(ContractError, match=code):
            runner.run()
        row = runner.journal.read()
        assert row["status"] == "needs_attention"
        assert row["progress"]["error_code"] == code
        for terminal_cut in (False, True):
            with pytest.raises(Conflict, match="episode_editorial_continuation_not_available"):
                authorize(
                    runner.journal,
                    expected_revision=row["revision"],
                    reason="Repair",
                    additional_input=1000,
                    terminal_cut=terminal_cut,
                )
    before = len(model.requests), len(model.counts)
    progress = row["progress"]
    run_id = UUID(progress["writing_run_id"])
    assert progress["writing_runs"] == [str(run_id)]
    assert progress["revisions_used"] == (2 if refusal in ("author", "scope") else 3)
    if refusal is None:
        outcome = audit_outcome(EvaluationJournal(repo, scope[0]), run_id)
        assert outcome["status"] == "keep"
        assert "Они увидели эффект." in outcome["output"]["utterances"][0]["text"]
        assert runner.run() == row
    else:
        with pytest.raises(ContractError, match=code):
            runner.run()
    assert (len(model.requests), len(model.counts)) == before
    assert len(hosted.calls) == len(fetcher.calls) == 1
    assert len(speech.calls) == (refusal is None)
    stages = [body["metadata"]["podgen_stage"] for body in model.requests]
    assert [stage for stage in stages if stage in LAST_STAGES] == final_stages


def budget_extension(runner, amount):
    row = runner.journal.read()
    stop = budget_recovery.describe(runner.journal, row)
    return budget_recovery.Extension(row["revision"], stop["stop_id"], amount)


def with_limit(config, limit):
    return config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(writing_max_cost_usd=limit)))
    )


def test_local_repair_refusal_reuses_exact_count_and_writing_receipts(repo, scope, producer, monkeypatch):
    runner, _, model, speech, _ = setup_local_repair(repo, scope, producer, monkeypatch, limit="1.00")
    with pytest.raises(RunFailure, match=COST_FAILURE):
        runner.run()
    row = runner.journal.read()
    stop = budget_recovery.describe(runner.journal, row)
    assert stop["stage"] == "revise-3"
    assert stop["recorded_microusd"] == expected_cost(model)
    assert stop["limit_microusd"] == 1_000_000
    assert not speech.calls and not any(
        body["metadata"]["podgen_stage"] == "revise-3" for body in model.requests
    )
    before = sum(model.counts)
    row = runner.run(budget_extension=budget_extension(runner, "2.00"))
    assert row["status"] == "assembled"
    assert sum(model.counts) == before
    assert [body["metadata"]["podgen_stage"] for body in model.requests[-3:]] == LAST_STAGES
    run_id = UUID(row["progress"]["writing_run_id"])
    journal = EvaluationJournal(repo, scope[0])
    assert effective_cost_limit(journal, run_id) == 2_000_000
    assert spent(journal, run_id) == expected_cost(model)


class ExpensiveMaterialProvider(MaterialProvider):
    def count(self, body):
        # Only the writing child has this larger request, after research was requested.
        if self.requested and body["model"] == "claude-opus-5-5":
            return WireReply(b'{"input_tokens":120000}')
        return super().count(body)


def test_material_continuation_keeps_cumulative_authorization(repo, scope, producer, monkeypatch):
    model = ExpensiveMaterialProvider("draft")
    config, runner, _, _, _, _ = setup_episode(repo, scope, producer, monkeypatch, models=model)
    config = with_limit(config, "0.85")
    runner.research_provider = Provider(completed(), completed())
    prepare(repo, scope[0], config)
    with pytest.raises(RunFailure, match=COST_FAILURE):
        runner.run()
    with pytest.raises(RunFailure, match=COST_FAILURE):
        runner.run(budget_extension=budget_extension(runner, "1.00"))
    row = runner.journal.read()
    parent, child = map(UUID, row["progress"]["writing_runs"])
    journal = EvaluationJournal(repo, scope[0])
    billed = spent(journal, parent)
    policy = cost_budget.active(journal.manifest(child))
    assert policy["spent_before_microusd"] == billed
    assert effective_cost_limit(journal, child) == 1_000_000 - billed
    assert budget_recovery.describe(runner.journal, row)["limit_microusd"] == 1_000_000
    assert budget_recovery.describe(runner.journal, row)["recorded_microusd"] == billed
    row = runner.run(budget_extension=budget_extension(runner, "3.00"))
    assert row["status"] == "assembled"
    assert effective_cost_limit(journal, child) == 3_000_000 - billed
    assert billed + spent(journal, child) == expected_cost(model)
