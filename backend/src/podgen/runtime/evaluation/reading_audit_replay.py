"""Verify final decisions against both readings of the exact saved version; render human results."""

from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.persistence.database import one
from podgen.persistence.read_authorization import read_connection
from podgen.writing.reading_audit.consistency import from_manifest as consistency_from_manifest
from podgen.writing.revision import verification

from .episode_editorial_policy import may_rewrite, repair_round
from .reading_workflow import VERSION, combine, outcome_ref, round_stage


@dataclass(frozen=True)
class AuditedRecords:
    """The five immutable records actually checked by the complete replay."""

    outcome: dict
    manifest_ref: RuntimeRef
    manifest: dict
    script: dict
    reader: dict
    fact: dict


def _load_round(journal, run_id, index, round_ref, previous):
    """Read the expected script and both commissions from the same attempt lineage."""
    roles = {"reader": round_stage("reader-review", index), "fact": round_stage("fact-review", index)}
    with journal.read_operation():
        attempts = journal.attempts_many(run_id, roles.values())
        refs = {"round": RuntimeRef.model_validate(round_ref), "script": RuntimeRef.model_validate(previous)}
        for role, stage in roles.items():
            if not attempts[stage] or attempts[stage][-1]["status"] != "completed":
                raise Conflict("independent_round_reading_missing")
            invocation = attempts[stage][-1]
            for field in ("output", "request"):
                refs[role, field] = RuntimeRef(
                    record_kind="tool_execution", record_id=invocation[f"{field}_record_id"]
                )
        payloads = dict(zip(refs, journal.read_many(refs.values()), strict=True))
    record, script = payloads["round"], payloads["script"]
    commissions = []
    for role, stage in roles.items():
        if record["reading_refs"][role] != refs[role, "output"].model_dump(mode="json"):
            raise Conflict("independent_round_reading_mismatch")
        commissions.append(
            (role, stage, attempts[stage][-1], payloads[role, "output"], payloads[role, "request"])
        )
    return record, script, commissions


def audit_outcome(journal, run_id, read_parent):
    ref = outcome_ref(run_id)
    with journal.read_operation():
        with read_connection(journal.repo) as tx:
            journal.authorize(tx)
            if not one(
                tx,
                "SELECT record_id FROM runtime_records WHERE project_id=:p AND record_id=:r",
                p=journal.project,
                r=ref.record_id,
            ):
                return None
        manifest_ref = RuntimeRef(
            record_kind="context_assembly", record_id=journal.run(run_id)["manifest_id"]
        )
        outcome, manifest = journal.read_many([ref, manifest_ref])
    if (
        outcome.get("contract") != "independent-reading-outcome/1"
        or outcome.get("review_workflow") != VERSION
        or manifest.get("review_workflow") != VERSION
        or outcome.get("run_id") != str(run_id)
    ):
        raise Conflict("invalid_independent_outcome")
    from .editorial_continuation.manifest import KEY, load_seed, offset
    from .reading_rewrite_verification import verify_rewrite

    audit_materials = None
    if manifest.get("reading_audit_contract") is not None:
        from .reading_audit.replay import load_materials

        audit_materials = load_materials(journal, manifest)

    start = 1 if KEY in manifest else 0
    ordinary_limit = manifest["command"]["max_script_revisions"]
    repair = repair_round(manifest["command"])
    last = start + len(outcome["rounds"]) - 1
    if not outcome["rounds"] or last > (repair or ordinary_limit):
        raise Conflict("independent_round_limit_mismatch")
    previous = manifest["command"].get("initial_script_ref") or outcome["output_refs"]["draft"]
    if start:
        original, previous, readings, refs = load_seed(journal, manifest, read_parent)
        previous = verify_rewrite(journal, run_id, 1, previous, original, readings, refs, manifest)
    # The revision policy bounds this audit. Adjacent rounds share the same
    # immutable script, writer and two reports. Remote reads release all grants
    # before waiting, and publication authorizes the final binding separately.
    with journal.read_operation():
        for index, round_ref in enumerate(outcome["rounds"], start=start):
            record, script_record, commissions = _load_round(journal, run_id, index, round_ref, previous)
            script = script_record["output"]
            script_hash = digest(script)
            if (
                record["run_id"] != str(run_id)
                or record["index"] != index
                or record["script_ref"] != previous
                or record["script_hash"] != script_hash
                or start
                and record.get("global_revision_index") != offset(manifest) + index
            ):
                raise Conflict("independent_round_script_mismatch")
            readings = {}
            for origin, stage, invocation, output, request in commissions:
                if (
                    output["script_ref"] != previous
                    or output["script_hash"] != script_hash
                    or request["context"]["script_ref"] != previous
                    or request["context"]["script_hash"] != script_hash
                ):
                    raise Conflict("independent_round_reading_mismatch")
                if manifest.get("reading_audit_contract") is not None:
                    from .reading_audit.replay import verify_outcome_reading

                    verify_outcome_reading(
                        journal,
                        run_id,
                        stage,
                        manifest,
                        script,
                        previous,
                        invocation,
                        request["context"],
                        output,
                        audit_materials,
                    )
                elif verification.applies(stage, manifest.get(verification.KEY)):
                    from .recheck_source import verify_saved

                    verify_saved(
                        journal,
                        run_id,
                        stage,
                        previous,
                        script,
                        invocation,
                        request["context"],
                        output["output"],
                        version=manifest[verification.KEY],
                    )
                readings[origin] = output["output"]
            if record["decision"] != combine(
                readings, consistency_contract=consistency_from_manifest(manifest)
            ):
                raise Conflict("independent_round_decision_mismatch")
            can_rewrite = may_rewrite(manifest["command"], index, readings)
            if index < last:
                if not can_rewrite:
                    raise Conflict("independent_round_limit_mismatch")
                previous = verify_rewrite(
                    journal, run_id, index + 1, previous, script, readings, record["reading_refs"], manifest
                )
    expected_status = record["decision"]["recommendation"]
    if expected_status == "revise":
        if can_rewrite:
            raise Conflict("independent_round_limit_mismatch")
        expected_status = "revision_limit_exhausted"
    if (
        outcome["status"] != expected_status
        or outcome["script_ref"] != previous
        or outcome["script_hash"] != script_hash
        or outcome["output"] != script
        or outcome["reading_refs"] != record["reading_refs"]
    ):
        raise Conflict("independent_final_script_mismatch")
    if start:
        from .editorial_continuation.budget import split_usage

        if (
            outcome.get("revisions_completed") != offset(manifest) + index
            or outcome.get("max_total_revisions") != manifest[KEY]["max_total_revisions"]
            or outcome.get("usage_ledger") != split_usage(manifest, outcome["token_usage_or_reservation"])
        ):
            raise Conflict("editorial_continuation_outcome_mismatch")
    reports = {role: output for role, _, _, output, _ in commissions}
    return AuditedRecords(outcome, manifest_ref, manifest, script_record, reports["reader"], reports["fact"])
