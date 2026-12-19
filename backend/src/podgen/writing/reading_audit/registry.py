"""The audited reader and fact forms of each reading stage."""

from podgen.domain.errors import ContractError

from .schemas import AuditedFact, AuditedReader


def admitted_model(stage):
    """The complete saved report; a factual recheck's wire form expands into it."""
    if stage == "fact-review" or stage.startswith("fact-review-"):
        return AuditedFact
    if stage == "reader-review" or stage.startswith("reader-review-"):
        return AuditedReader
    raise ContractError("unknown_reading_audit_role")


def model(stage):
    if stage.startswith("fact-review-"):
        from .recheck_schema import FactRecheck

        return FactRecheck
    return admitted_model(stage)


def schema(stage, *, research=False):
    from .descriptions import describe_fact, describe_reader, describe_revision
    from .uncited import require_evidence_schema

    form = model(stage)
    result = form.model_json_schema()
    recheck = stage not in ("reader-review", "fact-review")
    if recheck:
        describe_revision(result, fact=form is not AuditedReader)
    if form is AuditedReader:
        describe_reader(result)
        # Generate the relation only after both sides have been written.
        properties = result["properties"]
        properties["finding_links"] = properties.pop("finding_links")
        result["required"] = [key for key in properties if key in result["required"]]
    else:
        describe_fact(result, recheck=recheck, research=research)
        require_evidence_schema(result)
    return result
