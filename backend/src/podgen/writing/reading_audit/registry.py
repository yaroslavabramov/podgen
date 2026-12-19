"""Select only explicitly pinned audit schemas; historical contracts remain independent."""

from podgen.domain.errors import ContractError

from . import FACT_SCHEMA, KEY, READER_SCHEMA, RECHECK_SCHEMA, VERSION
from .schemas import AuditedFact, AuditedReader


def from_manifest(manifest):
    value = manifest.get(KEY)
    if value is not None and (
        value != VERSION
        or manifest.get("reader_review_schema_version") != READER_SCHEMA
        or manifest.get("fact_review_schema_version") != FACT_SCHEMA
        or manifest.get("revision_verification_contract") != RECHECK_SCHEMA
    ):
        raise ContractError("reading_audit_contract_changed")
    if value is None and (
        manifest.get("reader_review_schema_version") == READER_SCHEMA
        or manifest.get("fact_review_schema_version") == FACT_SCHEMA
        or manifest.get("revision_verification_contract") == RECHECK_SCHEMA
    ):
        raise ContractError("reading_audit_pin_required")
    return value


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
    if stage == "fact-review" or stage.startswith("fact-review-"):
        return AuditedFact
    if stage == "reader-review" or stage.startswith("reader-review-"):
        return AuditedReader
    raise ContractError("unknown_reading_audit_role")


def schema(stage):
    if stage.startswith("fact-review-"):
        from .recheck_schema import schema as recheck_schema

        result = recheck_schema()
    else:
        from .consistency import describe
        from .descriptions import describe_fact, describe_reader

        result = model(stage).model_json_schema()
        (describe_fact if model(stage) is AuditedFact else describe_reader)(result)
        describe(result)
        if model(stage) is AuditedReader:
            # Generate the relation only after both sides have been written.
            properties = result["properties"]
            properties["finding_links"] = properties.pop("finding_links")
            result["required"] = [key for key in properties if key in result["required"]]
    if stage.startswith("fact-review"):
        from .uncited import require_evidence_schema

        require_evidence_schema(result)
    return result
