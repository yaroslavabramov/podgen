"""Consistency of factual admission, not server-side interpretation of the speech.

decision-findings/2 and /3 apply these rules. The reviewer owns the contextual
claim and evidential judgment; archived reports keep their original semantics.
"""

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text


def validate(output):
    audit = output["audit"]
    required = {
        key
        for link in output["finding_links"]
        if output["findings"][link["finding_index"]]["priority"] in ("important", "blocking")
        for key in link["decision_ids"]
    }
    unresolved = {
        row["decision_id"]
        for row in audit["claim_checks"]
        if row["verdict"] in ("contradicted", "unsupported")
    }
    if not unresolved <= required:
        raise ContractError("audit_fact_defect_requires_repair")
    if output["recommendation"] == "keep":
        if unresolved or any(row["verdict"] == "unchecked" for row in audit["claim_checks"]):
            raise ContractError("audit_fact_keep_incomplete")
        if any(row["status"] == "unchecked" for row in (*audit["coverage"], *audit["areas"])):
            raise ContractError("audit_fact_keep_incomplete")


def validate_retained(output, context):
    """Retaining a decision carries its verdict and bound evidence, not just its ID."""
    previous = {row["decision_id"]: row for row in context.get("previous_decisions", [])}
    current = {row["decision_id"]: row for row in output["audit"]["claim_checks"]}
    for disposition in output["previous_dispositions"]:
        if disposition["disposition"] != "retained":
            continue
        prior = previous[disposition["previous_decision_id"]]
        successors = [current[key] for key in disposition["current_decision_ids"]]
        if any(row["verdict"] != prior["verdict"] for row in successors):
            raise ContractError("audit_retained_verdict_changed")
        before = {(ref["from_review"], ref["evidence_id"]) for ref in prior["source_refs"]}
        after = {(ref["from_review"], ref["evidence_id"]) for row in successors for ref in row["source_refs"]}
        if not before <= after:
            raise ContractError("audit_retained_evidence_missing")


def describe(schema):
    if "FactAudit" not in schema.get("$defs", {}):
        return
    props, definitions = schema["properties"], schema["$defs"]
    props["finding_links"]["description"] = prompt_text("fact-admissibility", "finding_links")
    props["recommendation"]["description"] = prompt_text("fact-admissibility", "recommendation")
    definitions["ClaimCheck"]["properties"]["contextual_meaning"]["description"] += prompt_text(
        "fact-admissibility", "ClaimCheck.contextual_meaning.addendum"
    )
    definitions["ClaimCheck"]["properties"]["verdict"]["description"] += prompt_text(
        "fact-admissibility", "ClaimCheck.verdict.addendum"
    )
    disposition = definitions.get("DecisionDisposition", definitions.get("ChangedDecision"))
    disposition["properties"]["disposition"]["description"] += prompt_text(
        "fact-admissibility", "disposition.addendum"
    )
    definitions["LateFinding"]["properties"]["grounds"]["description"] += prompt_text(
        "fact-admissibility", "LateFinding.grounds.addendum"
    )
