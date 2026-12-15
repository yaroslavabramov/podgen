"""A source-less approval cannot clear a claim or discard unrelated editorial work."""

import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.request_payload import request_payload
from podgen.runtime.models.contracts import WireReply
from podgen.writing.reading_audit.consistency import DELTA_VERSION, EVIDENCE_VERSION
from podgen.writing.reading_audit.recheck_merge import expand
from podgen.writing.reading_audit.registry import schema
from podgen.writing.reading_audit.uncited import defer_uncited, require_reassessment
from podgen.writing.reading_audit.validation import validate
from tests.reading_audit_cases import SCRIPT, report
from tests.reading_audit_provider import AuditProvider
from tests.support.editorial_independence import invoke
from tests.support.local_readmission import resume, stages, start
from tests.support.own_plan import own_dataset as own_dataset


def append_check(output, anchor):
    check = deepcopy(output["audit"]["claim_checks"][0])
    check.update(decision_id="D2", anchors=[anchor], verdict="supported", source_refs=[])
    output["audit"]["claim_checks"].append(check)
    output["audit"]["coverage"][-1]["decision_ids"].append("D2")
    return check


@pytest.mark.parametrize("stage", ["fact-review", "fact-review-1"])
def test_provider_schema_requires_evidence_only_for_established_verdicts(stage):
    def validator(version):
        spec = schema(stage, consistency_contract=version)
        rows = spec["$defs"]["FactAudit"]["properties"]["claim_checks"]
        return Draft202012Validator({"$defs": spec["$defs"], **rows["items"]})

    old, current = validator(DELTA_VERSION), validator(EVIDENCE_VERSION)
    check = report(fact=True)["audit"]["claim_checks"][0]
    assert current.is_valid(check)
    check["source_refs"] = []
    for verdict in ("supported", "contradicted", "unsupported", "unchecked"):
        check["verdict"] = verdict
        assert old.is_valid(check)
        assert current.is_valid(check) == (verdict in ("unchecked", "unsupported"))


@pytest.mark.parametrize("case", ["keep", "contradiction", "linked", "optional"])
def test_never_defer_an_approval_or_a_finding_basis(case):
    output = report(fact=True, required=case != "keep")
    check = append_check(output, dict(utterance_index=1, quote=SCRIPT["utterances"][1]["text"]))
    if case == "contradiction":
        check["verdict"] = "contradicted"
    if case == "linked":
        output["finding_links"][0]["decision_ids"].append("D2")
    if case == "optional":
        output["findings"][0]["priority"] = "optional"
    original = deepcopy(output)
    assert defer_uncited(output) == []
    assert output == original
    with pytest.raises(ContractError):
        validate(
            output,
            SCRIPT,
            dict(phase="first", assignments=[]),
            fact=True,
            consistency_contract=EVIDENCE_VERSION,
        )


def test_unchanged_uncited_check_cannot_be_implicitly_confirmed():
    first = report(fact=True, required=True)
    append_check(first, dict(utterance_index=1, quote=SCRIPT["utterances"][1]["text"]))
    deferred = defer_uncited(first)
    previous = first["audit"]["claim_checks"]
    decisions = [dict(check, anchor_version="current", requires_update=False) for check in previous]
    require_reassessment(decisions, deferred)
    assert [row["requires_update"] for row in decisions] == [False, True]
    context = dict(phase="recheck", previous_decisions=decisions)
    wire = dict(
        retained_confirmation=dict(confirmed=True, grounds="All words are unchanged."),
        previous_dispositions=[],
        audit=dict(claim_checks=[]),
    )
    with pytest.raises(ContractError, match="audit_delta_changed_decision_unaddressed"):
        expand(wire, context, previous)


class UncitedProvider(AuditProvider):
    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        if stage not in ("fact-review", "fact-review-1"):
            return reply
        envelope = json.loads(reply.body)
        message = next((row for row in envelope["output"] if row["type"] == "message"), None)
        if not message:
            return reply
        payload = request_payload(dict(body, input=[x for x in body["input"] if x.get("role") == "user"]))
        content = message["content"][0]
        value = json.loads(content["text"])
        if stage == "fact-review":
            rows = payload["script"]["utterances"]
            append_check(value, dict(utterance_index=len(rows) - 1, quote=rows[-1]["text"]))
        else:
            check = next(
                x for x in payload["audit_context"]["previous_decisions"] if x["decision_id"] == "D2"
            )
            assert check["anchor_version"] == "current"
            assert check["requires_update"] and check["verdict"] == "unchecked" and check["update_reason"]
            change = next(x for x in value["previous_dispositions"] if x["previous_decision_id"] == "D2")
            change.update(
                disposition="retired",
                current_decision_ids=[],
                reason="No factual assertion in this question.",
            )
        content["text"] = json.dumps(value, ensure_ascii=False)
        return WireReply(json.dumps(envelope, ensure_ascii=False).encode())


@pytest.mark.parametrize("version", [DELTA_VERSION, EVIDENCE_VERSION])
def test_missing_evidence_reuse_recheck_and_replay(own_dataset, tmp_path, monkeypatch, version):
    monkeypatch.setattr("podgen.runtime.evaluation.manifest.CONSISTENCY_VERSION", version)
    prefix, options, provider, journal = start(own_dataset, tmp_path, monkeypatch, UncitedProvider)
    run = options["run_id"]
    result = invoke(prefix, "run", **options)
    if version == DELTA_VERSION:
        assert result == 2
        parent = journal.invocation(run, "fact-review")
        assert parent["status"] == "validation_failed"
        previous = stages(provider)
        assert resume(prefix, run, tmp_path, "--readmit-reading", str(parent["invocation_id"])) == 0
        assert stages(provider)[len(previous)] == "revise-1"
    else:
        assert result == 0
    assert stages(provider).count("fact-review") == 2  # tool request and final response
    saved = journal.output(journal.invocation(run, "fact-review"))
    assert saved["wire_output"]["audit"]["claim_checks"][-1]["verdict"] == "supported"
    assert saved["output"]["audit"]["claim_checks"][-1]["verdict"] == "unchecked"
    assert saved["reading_audit"]["deferred_evidence_checks"] == ["D2"]
    assert len(saved["output"]["findings"]) == 1
    count = len(provider.requests)
    assert resume(prefix, run, tmp_path) == 0
    assert len(provider.requests) == count
