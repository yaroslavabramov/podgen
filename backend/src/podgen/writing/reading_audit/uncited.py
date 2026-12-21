"""An uncited positive verdict can await an already-required revision, never authorize release."""

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text


def _uncited(output):
    return [
        row
        for row in output["audit"]["claim_checks"]
        if row["verdict"] in ("supported", "contradicted") and not row["source_refs"]
    ]


def eligible(output):
    if output["recommendation"] != "revise" or not any(
        finding["priority"] in ("important", "blocking") for finding in output["findings"]
    ):
        return False
    linked = {key for link in output["finding_links"] for key in link["decision_ids"]}
    missing = _uncited(output)
    return bool(missing) and all(
        row["verdict"] == "supported" and row["decision_id"] not in linked for row in missing
    )


def defer_uncited(output):
    """Only the normalized copy changes. The original verdict and complete wire response stay frozen."""
    if not eligible(output):
        return []
    pending = []
    for row in _uncited(output):
        row["verdict"] = "unchecked"
        pending.append(row["decision_id"])
    return pending


def require_reassessment(decisions, deferred):
    pending = set(deferred)
    for row in decisions:
        if row["decision_id"] in pending:
            if row["verdict"] != "unchecked" or row["source_refs"]:
                raise ContractError("audit_deferred_verdict_changed")
            row["requires_update"] = True
            row["update_reason"] = prompt_text("reading-audit", "update_reason")
            pending.remove(row["decision_id"])
    if pending:
        raise ContractError("audit_deferred_decision_missing")


def require_evidence_schema(schema):
    """Constrain the provider's verdict and citations together, keeping the stored row shape."""
    from copy import deepcopy

    definitions = schema["$defs"]
    cited = definitions["ClaimCheck"]
    unresolved = deepcopy(cited)
    unresolved["title"] = "UnresolvedClaimCheck"
    # Distinct opening keys let a structured decoder select a branch immediately.
    fields = unresolved["properties"]
    fields["verdict"].update(
        enum=["unchecked", "unsupported"], description=prompt_text("reading-audit", "verdict.unresolved")
    )
    unresolved["properties"] = {"verdict": fields.pop("verdict"), **fields}
    unresolved["required"] = list(unresolved["properties"])
    # Starting with decision_id commits the decoder to citing evidence.
    # A cited passage may still leave the claim unresolved.
    cited["properties"]["verdict"]["description"] = prompt_text("reading-audit", "verdict.cited")
    cited["properties"]["source_refs"]["minItems"] = 1
    definitions["UnresolvedClaimCheck"] = unresolved
    items = definitions["FactAudit"]["properties"]["claim_checks"]
    items["items"] = {"anyOf": [items["items"], {"$ref": "#/$defs/UnresolvedClaimCheck"}]}
