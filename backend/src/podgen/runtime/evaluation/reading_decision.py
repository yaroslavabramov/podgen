"""One decision policy for an active review and a full replay from durable records."""

from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.writing.reading_audit.consistency import from_manifest as consistency_from_manifest

from .episode_editorial_policy import may_rewrite
from .reading_workflow import combine


@dataclass(frozen=True)
class AuditedRecords:
    """The five immutable records checked by a live review or an archive audit."""

    outcome: dict
    manifest_ref: RuntimeRef
    manifest: dict
    script: dict
    reader: dict
    fact: dict


def decide(manifest, index, readings):
    decision = combine(readings, consistency_contract=consistency_from_manifest(manifest))
    status = decision["recommendation"]
    if status == "revise":
        status = None if may_rewrite(manifest["command"], index, readings) else "revision_limit_exhausted"
    return decision, status


def verify_terminal(manifest, index, record, outcome, script, expected_status):
    from .editorial_continuation.manifest import KEY, offset

    if expected_status is None:
        raise Conflict("independent_round_limit_mismatch")
    if (
        outcome["status"] != expected_status
        or outcome["script_ref"] != record["script_ref"]
        or outcome["script_hash"] != digest(script["output"])
        or outcome["output"] != script["output"]
        or outcome["reading_refs"] != record["reading_refs"]
    ):
        raise Conflict("independent_final_script_mismatch")
    if KEY in manifest:
        from .editorial_continuation.budget import split_usage

        if (
            outcome.get("revisions_completed") != offset(manifest) + index
            or outcome.get("max_total_revisions") != manifest[KEY]["max_total_revisions"]
            or outcome.get("usage_ledger") != split_usage(manifest, outcome["token_usage_or_reservation"])
        ):
            raise Conflict("editorial_continuation_outcome_mismatch")
