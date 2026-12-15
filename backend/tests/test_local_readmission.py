"""A retained decision that omits frozen evidence: /3 carries it; a saved /2 rejection is readmitted locally."""

import json

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.evaluation.usage import attempt_usage, unsent_without_generation
from tests.support.editorial_independence import invoke
from tests.support.local_readmission import PACKET, resume, stages, start
from tests.support.own_plan import own_dataset as own_dataset

PREVIOUS = dict(from_review="previous", evidence_id="H1")


def test_archived_v3_carries_retained_evidence_and_replays(own_dataset, tmp_path, monkeypatch):
    monkeypatch.setattr("podgen.runtime.evaluation.manifest.CONSISTENCY_VERSION", "decision-findings/3")
    prefix, options, provider, journal = start(own_dataset, tmp_path, monkeypatch)
    assert invoke(prefix, "run", **options) == 0
    run_id = options["run_id"]
    assert journal.manifest(run_id)["reading_audit_consistency_contract"] == "decision-findings/3"
    row = journal.invocation(run_id, "fact-review-1")
    assert row["attempt_kind"] == "role"
    stored = journal.output(row)
    assert stored["wire_output"]["audit"]["claim_checks"][0]["source_refs"] == [PACKET]
    assert stored["output"]["audit"]["claim_checks"][0]["source_refs"] == [PACKET, PREVIOUS]
    assert stored["reading_audit"]["retained_evidence_carried"] == [
        dict(previous_decision_id="D1", current_decision_ids=["D1"], source_refs=[PREVIOUS])
    ]
    assert "admission_contract" not in stored["reading_audit"]
    assert stored["reading_audit"]["resolved_evidence"]["previous:H1"]["original_id"] == "E1"
    count = len(provider.requests)
    assert resume(prefix, run_id, tmp_path) == 0
    assert len(provider.requests) == count


def test_saved_rejection_is_readmitted_once_without_a_model_call(own_dataset, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("podgen.runtime.evaluation.manifest.CONSISTENCY_VERSION", "decision-findings/2")
    prefix, options, provider, journal = start(own_dataset, tmp_path, monkeypatch)
    assert invoke(prefix, "run", **options) == 2
    run_id = options["run_id"]
    assert journal.manifest(run_id)["reading_audit_consistency_contract"] == "decision-findings/2"
    rejected = journal.invocation(run_id, "fact-review-1")
    assert rejected["status"] == "validation_failed"
    assert journal.run(run_id)["failure_code"] == "independent_reading_output_invalid"
    paid = stages(provider)
    assert paid[-1] == "fact-review-1"

    # Only the rejected current reading is eligible; a completed one is not.
    completed = journal.invocation(run_id, "fact-review")
    capsys.readouterr()
    assert resume(prefix, run_id, tmp_path, "--readmit-reading", str(completed["invocation_id"])) == 2
    assert json.loads(capsys.readouterr().err)["code"] == "local_readmission_not_eligible"
    assert len(journal.attempts(run_id, "fact-review-1")) == 1

    assert resume(prefix, run_id, tmp_path, "--readmit-reading", str(rejected["invocation_id"])) == 0
    after = stages(provider)[len(paid) :]
    assert "fact-review-1" not in after and after == ["revise-2", "reader-review-2", "fact-review-2"]
    row = journal.invocation(run_id, "fact-review-1")
    assert (row["attempt_kind"], row["operation_kind"], row["status"]) == (
        "local_readmission",
        "role",
        "completed",
    )
    assert row["parent_invocation_id"] == rejected["invocation_id"]
    assert attempt_usage(journal, row, 24576) == dict(input=0, output=0)
    stored = journal.output(row)
    assert stored["wire_output"]["audit"]["claim_checks"][0]["source_refs"] == [PACKET]
    assert stored["output"]["audit"]["claim_checks"][0]["source_refs"] == [PACKET, PREVIOUS]
    assert stored["reading_audit"]["admission_contract"] == "decision-findings/3"
    assert stored["reading_audit"]["retained_evidence_carried"][0]["source_refs"] == [PREVIOUS]
    assert journal.manifest(run_id)["reading_audit_consistency_contract"] == "decision-findings/2"
    authorization = journal.read(
        RuntimeRef(record_kind="tool_execution", record_id=row["request_record_id"])
    )["authorization"]
    assert authorization["kind"] == "local-readmission/2"
    assert authorization["failure_code"] == "audit_retained_evidence_missing"
    assert authorization["target_invocation_id"] == str(rejected["invocation_id"])

    # Replay re-verifies the readmitted report and repeats no work; the grant is single-use.
    count = len(provider.requests)
    assert resume(prefix, run_id, tmp_path) == 0
    assert resume(prefix, run_id, tmp_path, "--readmit-reading", str(rejected["invocation_id"])) == 0
    assert len(provider.requests) == count
    assert len(journal.attempts(run_id, "fact-review-1")) == 2
    exported = json.loads((tmp_path / "export/run.json").read_text())
    assert exported["status"] != "needs_attention"
    assert exported["unknown_usage_invocations"] == []


def test_a_readmitted_selection_repair_has_no_generation_or_unknown_usage():
    row = dict(
        attempt_kind="local_readmission",
        operation_kind="anchor_repair",
        input_tokens=None,
        output_tokens=None,
    )
    assert unsent_without_generation(None, row)
    assert attempt_usage(None, row, 24576) == dict(input=0, output=0)
