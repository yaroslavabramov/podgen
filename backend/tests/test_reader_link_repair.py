"""A rejected listener report gets one bounded correction before writer handoff."""

import json
from uuid import UUID

import pytest

from podgen.domain.errors import RunFailure
from podgen.episodes.production.prepare import prepare
from podgen.runtime.editorial.contracts import WritingRunCommand
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.request_payload import request_payload
from podgen.runtime.editorial.service import WritingService
from tests.episode_production_support import setup_episode
from tests.reading_audit_cases import report
from tests.research_material_provider import ResearchProvider
from tests.revision_providers import reply


class LinkProvider(ResearchProvider):
    def __init__(self, stage, resolve):
        super().__init__()
        self.stage = stage
        self.resolve = resolve
        self.rejected = None
        self.links = [dict(finding_index=0, decision_ids=["D1"])]

    def submit(self, body, *, client_request_id):
        if body["metadata"]["podgen_stage"] != self.stage:
            return super().submit(body, client_request_id=client_request_id)
        self.requests.append(body)
        data = request_payload(body)
        if body["text"]["format"]["name"] == "reader_links":
            assert not body.get("tools") and "script" not in data
            assert data["errors"] == [{"missing_required_decision_ids": ["D1"]}]
            assert data["rejected_links"] == self.rejected["finding_links"]
            assert data["findings"][0]["problem"] == self.rejected["findings"][0]["observation"]
            return reply(body, dict(finding_links=self.links if self.resolve else []))
        assert self.rejected is None
        assert list(body["text"]["format"]["schema"]["properties"])[-1] == "finding_links"
        data = report(data["script"], context=data["audit_context"], required=True)
        first = data["audit"]["judgments"][0]
        data["audit"]["judgments"].append(dict(first, decision_id="D2", verdict="acceptable"))
        data["finding_links"] = [dict(finding_index=0, decision_ids=["D2"])]
        self.rejected = data
        return reply(body, data)


@pytest.mark.parametrize(
    "stage,resolve", [("reader-review", True), ("reader-review", False), ("reader-review-1", True)]
)
def test_link_repair_is_bounded_and_preserves_the_original_reading(
    repo, scope, producer, monkeypatch, stage, resolve
):
    config, runner, _, _, _, _ = setup_episode(repo, scope, producer, monkeypatch)
    models = LinkProvider(stage, resolve)
    runner.writer.provider_factory = lambda _: models
    prepare(repo, scope[0], config)
    if resolve:
        result = runner.run()
        assert result["status"] == "assembled"
        run_id = UUID(result["progress"]["writing_run_id"])
    else:
        with pytest.raises(RunFailure, match="independent_reading_output_invalid") as failure:
            runner.run()
        run_id = failure.value.run_id
    journal = WritingJournal(repo, scope[0])
    original, repair = journal.attempts(run_id, stage)
    assert original["failure_code"] == "audit_negative_decision_unlinked"
    assert repair["operation_kind"] == "link_repair"
    assert repair["parent_invocation_id"] == original["invocation_id"]
    received = json.loads(journal.last_response(original))["output"][0]["content"][0]["text"]
    assert json.loads(received) == models.rejected
    assert len([q for q in models.requests if q["metadata"]["podgen_stage"] == stage]) == 2
    if not resolve:
        assert repair["status"] == "validation_failed"
        assert not any(q["metadata"]["podgen_stage"].startswith("revise") for q in models.requests)
        return
    assert journal.output(repair)["output"] == dict(models.rejected, finding_links=models.links)
    revision = "revise-1" if stage == "reader-review" else "revise-2"
    writer = next(q for q in models.requests if q["metadata"]["podgen_stage"] == revision)
    assert (
        request_payload(writer)["revision_tasks"][0]["problem"]
        == models.rejected["findings"][0]["observation"]
    )

    def forbidden(profile):
        pytest.fail("replay must reuse the accepted correction")

    command = WritingRunCommand.model_validate(journal.manifest(run_id)["command"])
    assert WritingService(repo, forbidden).run(command)["review_status"] == "keep"
