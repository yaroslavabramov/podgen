"""Negative decisions cannot disappear; optional findings and explicit gaps remain editorial choices."""

from copy import deepcopy

import pytest

from podgen.domain.errors import ContractError
from podgen.runtime.editorial.reading_cycle import combine
from podgen.writing.reading_audit.input import initial_context
from podgen.writing.reading_audit.registry import model
from podgen.writing.reading_audit.validation import validate
from tests.reading_audit_cases import SCRIPT, report
from tests.revision_cases import scope


def contradictory(fact, verdict=None):
    value = report(fact=fact, required=True)
    if verdict is not None:
        value["audit"]["claim_checks" if fact else "judgments"][0]["verdict"] = verdict
    value.update(findings=[], finding_links=[], recommendation="keep", revision_scope=scope("none"))
    return value


@pytest.mark.parametrize(
    "fact,verdict", [(False, "needs_change"), (True, "contradicted"), (True, "unsupported")]
)
def test_negative_keep_without_finding_fails_validation_and_final_assembly(fact, verdict):
    value = (
        model("fact-review" if fact else "reader-review")
        .model_validate(contradictory(fact, verdict))
        .model_dump(mode="json")
    )
    with pytest.raises(ContractError, match="audit_negative_decision_unlinked"):
        validate(value, SCRIPT, initial_context(fact=fact), fact=fact)
    readings = {"fact" if fact else "reader": value, "reader" if fact else "fact": report(fact=not fact)}
    with pytest.raises(ContractError, match="audit_negative_decision_unlinked"):
        combine(readings)


def test_another_linked_decision_does_not_discharge_the_negative_one():
    value = report(required=True)
    positive = deepcopy(value["audit"]["judgments"][0])
    positive.update(decision_id="D2", verdict="acceptable")
    value["audit"]["judgments"].append(positive)
    value["finding_links"][0]["decision_ids"] = ["D2"]
    with pytest.raises(ContractError, match="audit_negative_decision_unlinked"):
        combine(dict(reader=value))
