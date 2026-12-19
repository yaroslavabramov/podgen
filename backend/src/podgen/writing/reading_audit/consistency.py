"""Report consistency; reviewers still choose materiality and finding priority."""

from collections import Counter

from podgen.domain.errors import ContractError

LINK_ERRORS = frozenset(
    {"audit_findings_unlinked", "audit_unknown_decision", "audit_negative_decision_unlinked"}
)


def link_errors(output):
    """Use the same diagnostics for admission and the editor's correction request."""
    audit = output["audit"]
    decisions = audit.get("claim_checks", audit.get("judgments", []))
    ids = {row["decision_id"] for row in decisions}
    links = output["finding_links"]
    indexes = Counter(row["finding_index"] for row in links)
    expected = set(range(len(output["findings"])))
    errors = {}
    if set(indexes) != expected or any(count > 1 for count in indexes.values()):
        errors["audit_findings_unlinked"] = dict(
            missing_finding_indexes=sorted(expected - indexes.keys()),
            unknown_finding_indexes=sorted(indexes.keys() - expected),
            repeated_finding_indexes=sorted(i for i, count in indexes.items() if count > 1),
        )
    linked = {key for row in links for key in row["decision_ids"]}
    if not linked <= ids:
        errors["audit_unknown_decision"] = dict(unknown_decision_ids=sorted(linked - ids))
    negative = {
        row["decision_id"]
        for row in decisions
        if row["verdict"] in ("needs_change", "contradicted", "unsupported")
    }
    if not negative <= linked:
        errors["audit_negative_decision_unlinked"] = dict(
            missing_required_decision_ids=sorted(negative - linked)
        )
    return errors


def validate(output):
    if "audit" not in output or "finding_links" not in output:
        raise ContractError("audit_consistency_report_missing")
    if errors := link_errors(output):
        raise ContractError(next(iter(errors)))
    if "claim_checks" in output["audit"]:
        from .admissibility import validate as validate_admissibility

        validate_admissibility(output)


def describe(schema):
    from .admissibility import describe as describe_admissibility

    schema["properties"]["finding_links"]["description"] += (
        " Every current reader needs_change or fact contradicted or unsupported decision must be linked to an actual finding."
        " Choose priority and recommendation using the existing rules of your role; optional may accompany keep;"
        " important or blocking findings require revision. An unchecked decision"
        " does not automatically require a finding or a mandatory repair."
    )
    describe_admissibility(schema)
