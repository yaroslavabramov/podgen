"""Coverage and reference checks cannot manufacture checked decisions or contextual truth."""

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from podgen.domain.errors import ContractError
from podgen.writing.fact_review import snapshot_model as fact_snapshot
from podgen.writing.reader_schema import snapshot_model as reader_snapshot
from podgen.writing.reading_audit.input import initial_context
from podgen.writing.reading_audit.registry import model, schema
from podgen.writing.reading_audit.validation import validate
from podgen.writing.roles import WriteOutput
from tests.reading_audit_cases import SCRIPT, recheck_context, report


@pytest.mark.parametrize("role", ["reader-review", "fact-review"])
def test_only_rechecks_teach_the_model_to_assess_previous_work(role):
    first = schema(role)
    followup = schema(role + "-1")
    for field in ("assignment_results", "previous_dispositions", "late_findings", "effect_on_episode"):
        assert field in first["required"]
        assert "description" not in first["properties"][field]
        assert followup["properties"][field]["description"]
    for relation in ("AssignmentResult", "DecisionDisposition", "LateFinding"):
        assert not any("description" in item for item in first["$defs"][relation]["properties"].values())
    if role == "fact-review":
        for form, retained in ((first, False), (followup, True)):
            evidence = form["$defs"]["EvidenceRef"]["properties"]
            assert ("previous" in evidence["from_review"]["description"]) == retained
            assert ("H" in evidence["evidence_id"]["description"].split()) == retained


@pytest.mark.parametrize("suffix", ["", "-1"])
def test_review_form_explains_only_applicable_verdicts(suffix):
    reader = schema("reader-review" + suffix)
    reader_links = reader["properties"]["finding_links"]["description"]
    assert "needs_change" in reader_links
    assert "contradicted" not in reader_links
    fact = schema("fact-review" + suffix)
    assert "needs_change" not in fact["properties"]["finding_links"]["description"]
    labels = {"supported", "contradicted", "unsupported", "unchecked"}
    for name in ("ClaimCheck", "UnresolvedClaimCheck"):
        verdict = fact["$defs"][name]["properties"]["verdict"]
        explained = verdict["description"].lower().split()
        assert labels.intersection(explained) == set(verdict["enum"])


@pytest.mark.parametrize("stage", ["fact-review", "fact-review-1"])
def test_citing_a_passage_allows_an_inconclusive_verdict(stage):
    form = schema(stage)
    definitions = form["$defs"]
    items = definitions["FactAudit"]["properties"]["claim_checks"]["items"]
    check = report(fact=True)["audit"]["claim_checks"][0]
    validator = Draft202012Validator({"$defs": definitions, **items})
    # Structured output commits to a branch when the first field is emitted.
    cited = definitions["ClaimCheck"]["properties"]
    assert next(iter(cited)) == "decision_id"
    assert "unsupported" in cited["verdict"]["enum"]
    for verdict in ("supported", "contradicted", "unsupported", "unchecked"):
        validator.validate(dict(check, verdict=verdict))
        no_evidence = dict(check, verdict=verdict, source_refs=[])
        assert validator.is_valid(no_evidence) == (verdict in ("unsupported", "unchecked"))


@pytest.mark.parametrize("fact", [False, True])
def test_full_first_audit_and_recheck_keep_raw_reason_and_separate_compact_memory(fact):
    for context in (initial_context(fact=fact), recheck_context(fact=fact)):
        value = report(fact=fact, context=context)
        parsed = model("fact-review" if fact else "reader-review").model_validate(value)
        parsed.validate_against(WriteOutput.model_validate(SCRIPT))
        if not fact:
            validate(parsed.model_dump(mode="json"), SCRIPT, context, fact=fact)
        decision = value["audit"]["claim_checks" if fact else "judgments"][0]
        assert len(decision["rationale"]) > 1600
        assert parsed.model_dump(mode="json") == value
        assert schema("fact-review" if fact else "reader-review")["additionalProperties"] is False


def test_new_snapshot_is_explicit_even_with_no_findings_and_pin_mix_is_rejected():
    assert reader_snapshot(report()).__name__ == "AuditedReader"
    assert fact_snapshot(report(fact=True)).__name__ == "AuditedFact"


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "overlap",
        "out_of_order",
        "unknown_decision",
        "voice_missing",
        "causality_without_causal_decision",
        "effect",
        "too_long_memory",
    ],
)
def test_incomplete_or_contradictory_report_is_not_a_complete_audit(fault):
    fact = fault == "causality_without_causal_decision"
    value = report(fact=fact)
    audit = value["audit"]
    if fault == "missing":
        audit["coverage"][0]["last_utterance_index"] = 0
    elif fault == "overlap":
        audit["coverage"].append(deepcopy(audit["coverage"][0]))
    elif fault == "out_of_order":
        audit["coverage"][0]["first_utterance_index"] = 1
    elif fault == "unknown_decision":
        audit["coverage"][0]["decision_ids"] = ["D99"]
    elif fault == "voice_missing":
        audit["areas"] = [row for row in audit["areas"] if row["aspect"] != "voice"]
    elif fault == "causality_without_causal_decision":
        next(row for row in audit["areas"] if row["aspect"] == "causality").update(
            status="reviewed", decision_ids=["D1"]
        )
    elif fault == "effect":
        value["effect_on_episode"] = "An invented edit on a first pass."
    else:
        audit["judgments"][0]["memory_summary"] = "x" * 1601
    with pytest.raises((ContractError, ValidationError)):
        parsed = model("fact-review" if fact else "reader-review").model_validate(value)
        validate(parsed.model_dump(mode="json"), SCRIPT, initial_context(fact=fact), fact=fact)


def test_empty_findings_does_not_imply_checked_work_and_explicit_gaps_are_retained():
    value = report()
    value["audit"]["coverage"][0].update(
        status="unchecked", decision_ids=[], explanation="Explicitly not processed."
    )
    for row in value["audit"]["areas"]:
        row.update(status="unchecked", decision_ids=[], explanation="Not audited.")
    value["audit"]["judgments"] = []
    parsed = model("reader-review").model_validate(value)
    validate(parsed.model_dump(mode="json"), SCRIPT, initial_context(fact=False), fact=False)
    assert parsed.audit.coverage[0].status == "unchecked" and not parsed.findings


@pytest.mark.parametrize(
    "fault",
    ["lost_disposition", "unlinked_late", "unknown_prior", "gap_outside", "open_optional", "open_keep"],
)
def test_late_findings_and_open_original_assignments_have_bound_actual_basis(fault):
    context = recheck_context(fact=True)
    value = report(
        fact=True, context=context, required=True, still_open=True, source_id="H1", source_review="previous"
    )
    if fault == "lost_disposition":
        value["previous_dispositions"] = []
    elif fault == "unlinked_late":
        value["late_findings"] = []
    elif fault == "unknown_prior":
        value["late_findings"][0]["previous_decision_ids"] = ["D99"]
    elif fault == "gap_outside":
        value["late_findings"][0]["previous_coverage_indices"] = [99]
    elif fault == "open_optional":
        value["findings"][0]["priority"] = "optional"
    else:
        value.update(recommendation="keep")
    with pytest.raises((ContractError, ValidationError)):
        parsed = model("fact-review-1").model_validate(value)
        validate(parsed.model_dump(mode="json"), SCRIPT, context, fact=True)


@pytest.mark.parametrize("fact", [False, True])
def test_audit_anchors_participate_in_validation_and_address_only_repair(fact):
    from podgen.writing.anchor_selection import AnchorChoices, AnchorRepairPlan

    value = report(fact=fact)
    field = "claim_checks" if fact else "judgments"
    value["audit"][field][0]["anchors"][0]["utterance_index"] = 999
    parsed = model("fact-review" if fact else "reader-review").model_validate(value)
    script = WriteOutput.model_validate(SCRIPT)
    with pytest.raises(ValueError):
        parsed.validate_against(script)
    plan = AnchorRepairPlan.build(script, parsed)
    assert len(plan.broken) == 1 and plan.broken[0].group.startswith("audit_")
    repaired = plan.apply(
        AnchorChoices.model_validate(
            dict(choices=[dict(anchor_id=plan.broken[0].anchor_id, selector_id=plan.passages[0].selector_id)])
        )
    )
    expected = deepcopy(value)
    expected["audit"][field][0]["anchors"][0] = dict(utterance_index=0, quote=SCRIPT["utterances"][0]["text"])
    assert repaired.model_dump(mode="json") == expected


@pytest.mark.parametrize(
    "stage",
    ["reader-review", "fact-review", "reader-review-1", "fact-review-1", "reader-review-2", "fact-review-2"],
)
def test_all_audit_schemas_have_provider_supported_reference_nodes(stage):
    from podgen.runtime.editorial.workflow import response_schema
    from podgen.writing.revision.verification import bind_assignments
    from tests.support.model_wire_schema import assert_reference_nodes

    native = response_schema(stage)
    assert_reference_nodes(bind_assignments(native, dict(assignments=[dict(id="F1")])))


@pytest.mark.parametrize("stage", ["reader-review", "fact-review"])
def test_actual_first_audit_requests_have_provider_supported_reference_nodes(stage):
    from uuid import uuid4

    from podgen.runtime.evaluation.preview import preview_request
    from tests.source_excerpt_cases import data_and_profile
    from tests.support.model_wire_schema import assert_reference_nodes

    materials, _, _, _, script, _, _, _, profile = data_and_profile()
    body = preview_request(uuid4(), stage, profile(stage), materials, draft=script)
    assert_reference_nodes(body["text"]["format"]["schema"])
