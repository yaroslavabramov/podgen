"""The draft stage, writer material requests and script versions."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from uuid import UUID, uuid5

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one
from podgen.runtime.editorial.contracts import RunFailure, run_manifest_ref
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.profiles import stage_assignment
from podgen.runtime.editorial.turns import (
    StageCompletion,
    attempt_usage,
    prior_attempt_usage,
    request_payload,
)
from podgen.runtime.editorial.workflow import RoleOutputError, base_stage, load_unique_json, validate_output
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.compiler import COMPILER_VERSION
from podgen.writing import prompt_cache, story_planning
from podgen.writing.author_reply import MaterialRequest, offered
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.projection_versions import manifest_version
from podgen.writing.projections import indexed_draft
from podgen.writing.roles import WriteOutput


def script_view(invocation_id, output, previous=None):
    old = previous.get("spoken_view", []) if previous else []
    old_counts = Counter((item["speaker"], item["text"]) for item in old)
    new_counts = Counter((item["speaker"], item["text"]) for item in output["utterances"])
    exact = {
        (item["speaker"], item["text"]): item["utterance_id"]
        for item in old
        if old_counts[(item["speaker"], item["text"])] == 1
    }
    items = []
    for index, item in enumerate(output["utterances"]):
        key = (item["speaker"], item["text"])
        retained = key in exact and new_counts[key] == 1
        items.append(
            dict(
                utterance_id=exact[key] if retained else str(uuid5(invocation_id, f"utterance:{index}")),
                index=index,
                speaker=item["speaker"],
                text=item["text"],
                identity_basis="unique_exact_match" if retained else "new_unmapped",
            )
        )
    return items


CONTRACT = "writer-material-request/1"


class NeedsWritingMaterial(Exception):
    def __init__(self, result):
        self.result = result


def unwrap(raw, stage, projection):
    if not offered(stage, projection):
        return raw
    try:
        data = load_unique_json(raw)
    except ValueError as error:
        raise RoleOutputError([{"code": "invalid_author_result_json"}]) from error
    if not isinstance(data, dict) or set(data) != {"result"} or not isinstance(data["result"], dict):
        raise RoleOutputError([{"code": "expected_author_result"}])
    work = data["result"]
    if "material_request" in work:
        try:
            return MaterialRequest.model_validate(work)
        except ValidationError as error:
            raise RoleOutputError(
                [dict(path=list(e["loc"]), type=e["type"], message=e["msg"]) for e in error.errors()]
            ) from error
    try:
        return json.dumps(work, ensure_ascii=False, allow_nan=False)
    except ValueError as error:
        raise RoleOutputError([{"code": "invalid_author_result_json"}]) from error


def outcome_ref(run_id):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, CONTRACT))


def result(record):
    return {
        "run_id": record["run_id"],
        "case_id": record["case_id"],
        "status": "needs_attention",
        "review_status": "needs_material",
        "failure_code": "writer_needs_material",
        "stage": record["stage"],
        "material_request": record["material_request"],
        "material_request_ref": outcome_ref(UUID(record["run_id"])).model_dump(mode="json"),
        "last_script_ref": record["last_script_ref"],
        "token_usage_or_reservation": record["token_usage_or_reservation"],
        "semantic_acceptance": False,
        "production_ready": False,
    }


def pause(journal, command, invocation, query, *, script_ref, script, totals, prior, profile):
    current = journal.invocation(command.run_id, invocation["stage"])
    usage = attempt_usage(journal, current, profile.output_limit)
    ref = outcome_ref(command.run_id)
    record = {
        "contract": CONTRACT,
        "run_id": str(command.run_id),
        "case_id": command.case_id,
        "stage": current["stage"],
        "invocation_id": str(current["invocation_id"]),
        "request_ref": RuntimeRef(
            record_kind="tool_execution", record_id=current["request_record_id"]
        ).model_dump(mode="json"),
        "material_request": query.material_request.model_dump(mode="json"),
        "last_script_ref": script_ref,
        "last_script_hash": digest(script) if script is not None else None,
        "token_usage_or_reservation": {k: totals[k] + prior[k] + usage[k] for k in usage},
    }
    journal.complete(record, reference=ref)
    raise NeedsWritingMaterial(result(record))


def saved_result(journal, command):
    """The invocation transition commits the outcome, even if the process then stops."""
    ref = outcome_ref(command.run_id)
    with journal.repo.database.read_transaction() as tx:
        journal.authorize(tx)
        exists = one(
            tx,
            """SELECT 1 FROM runtime_records
               WHERE project_id=:p AND record_id=:ref AND record_kind=:kind""",
            p=command.project_id,
            ref=ref.record_id,
            kind=ref.record_kind,
        )
    if exists is None:
        return None
    record = journal.read(ref)
    if record.get("contract") != CONTRACT or record.get("run_id") != str(command.run_id):
        raise Conflict("writer_material_request_binding_mismatch")
    # Real semantic records have one representation across storage versions.
    # Only the journal knows how completion was recorded in each version.
    saved = next(
        (
            attempt
            for attempt in journal.attempts(command.run_id, record["stage"])
            if attempt["status"] == "completed" and attempt["output_record_id"] == ref.record_id
        ),
        None,
    )
    if saved is None:
        return None
    if (
        record["stage"] != saved["stage"]
        or record["invocation_id"] != str(saved["invocation_id"])
        or record["request_ref"]["record_id"] != str(saved["request_record_id"])
    ):
        raise Conflict("writer_material_request_binding_mismatch")
    script_ref = record["last_script_ref"]
    if (
        script_ref
        and digest(journal.read(RuntimeRef.model_validate(script_ref))["output"])
        != record["last_script_hash"]
    ):
        raise Conflict("writer_material_script_binding_mismatch")
    return result(record)


@dataclass(frozen=True)
class ReviewedScript:
    ref: dict
    script: dict
    reports: dict[str, "StageResult"]

    def records(self, script_ref, reading_refs):
        if self.ref != script_ref or self.reports.keys() != reading_refs.keys():
            raise Conflict("revision_readings_binding_mismatch")
        for origin, result in self.reports.items():
            if result.ref.model_dump(mode="json") != reading_refs[origin]:
                raise Conflict("revision_readings_binding_mismatch")
        return self.script, [self.reports[role].record for role in reading_refs]


@dataclass(frozen=True)
class Revision:
    """One completed rewrite and its original assignment, independent of the archive."""

    source: ReviewedScript
    result: "StageResult"
    writer: dict


@dataclass(frozen=True)
class PreviousReading:
    revision: dict
    before: dict
    writer: dict
    prior: dict
    prior_ref: RuntimeRef
    manifest: dict


def previous_reading(journal, run_id, stage, script, script_ref, manifest, active):
    """Use the committed pair in the live cycle. Rebuild it on replay or cross-run continuation."""
    role = "fact" if base_stage(stage) == "fact-review" else "reader"
    rewrite_stage = "revise-" + stage.rsplit("-", 1)[1]
    if active is None:
        from podgen.runtime.editorial.turns import commission_invocation

        revision = journal.invocation(run_id, rewrite_stage)
        if revision is None or revision["status"] != "completed":
            raise Conflict("audit_native_revision_missing")
        record = journal.output(revision)
        current = RuntimeRef(record_kind="tool_execution", record_id=revision["output_record_id"])
        prior_ref = RuntimeRef.model_validate(record["reading_refs"][role])
        previous, prior = journal.read_many([RuntimeRef.model_validate(record["script_ref"]), prior_ref])
        writer = request_payload(journal.request(commission_invocation(journal, revision)))
        prior_run = UUID(prior["run_id"])
        prior_manifest = manifest if prior_run == run_id else journal.manifest(prior_run)
        attempt = journal.invocation(prior_run, prior["stage"])
        if (
            attempt is None
            or attempt["status"] != "completed"
            or attempt["output_record_id"] != prior_ref.record_id
        ):
            raise Conflict("audit_previous_report_missing_or_mismatched")
    else:
        current, record = active.result.ref, active.result.record
        previous, writer, prior_manifest = active.source.script, active.writer, manifest
        report = active.source.reports[role]
        prior, prior_ref = report.record, report.ref
        if record["script_ref"] != active.source.ref or prior["run_id"] != str(run_id):
            raise Conflict("audit_previous_report_missing_or_mismatched")
    before = previous["output"]
    if (
        record["stage"] != rewrite_stage
        or record["run_id"] != str(run_id)
        or current.model_dump(mode="json") != script_ref
        or record["output"] != script
        or record["script_hash"] != digest(before)
        or writer["script"] != indexed_draft(before)
    ):
        raise Conflict("audit_revision_binding_mismatch")
    if (
        prior_ref.model_dump(mode="json") != record["reading_refs"][role]
        or base_stage(prior["stage"]) != base_stage(stage)
        or prior["script_ref"] != record["script_ref"]
        or prior["script_hash"] != digest(before)
    ):
        raise Conflict("audit_previous_report_missing_or_mismatched")
    return PreviousReading(record, before, writer, prior, prior_ref, prior_manifest)


def import_script(repo, project, raw):
    data = load_unique_json(raw)
    script = WriteOutput.model_validate(data).model_dump(mode="json")
    journal = WritingJournal(repo, project)
    ref = RuntimeRef(
        record_kind="tool_execution",
        record_id=uuid5(project, "imported-script:" + hashlib.sha256(raw).hexdigest()),
    )
    original = journal.blob(raw)
    journal.record(
        dict(
            contract="imported-writing-script/1",
            output=script,
            script_hash=digest(script),
            original_blob=original.model_dump(mode="json"),
            spoken_view=script_view(ref.record_id, script),
        ),
        record_id=ref.record_id,
    )
    return ref


def load_script(generation, project, ref, speaker_labels):
    return script_content(generation.get_runtime(project, ref), speaker_labels)


def script_content(record, speaker_labels):
    if record.get("contract") not in (
        "imported-writing-script/1",
        "writing-evaluation-output-v1",
        "writing-finalization-v1",
        "independent-reading-output/1",
        "independent-reading-outcome/1",
    ):
        raise ContractError("unsupported_initial_script_record")
    script = WriteOutput.model_validate(record["output"]).model_dump(mode="json")
    if {row["speaker"] for row in script["utterances"]} != set(speaker_labels):
        raise ContractError("initial_script_speaker_mismatch")
    return script


@dataclass(frozen=True)
class StageResult:
    """The record returned by a successful commit or a checked recovery."""

    record: dict
    ref: RuntimeRef
    input_tokens: int
    output_tokens_or_reservation: int
    declined: bool = False

    @property
    def output(self):
        return self.record["output"]


def execute_stage(
    stage,
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    outputs,
    records,
    totals,
    guard,
    own_plan=None,
):
    if stage != "draft":
        raise ContractError("unknown_writing_stage")
    references = run_references(materials, manifest)
    profile_ref = command.writer_profile_ref
    prompt_ref = ArtifactRef.model_validate(manifest["prompt_refs"][stage])
    invocation, profile, prompts = stage_assignment(
        journal, generation, command, profile_ref, stage, prompt_ref, need_prompt=True
    )
    instructions = prompts[stage]
    from podgen.runtime.editorial.plans import restore as restore_annex
    from podgen.runtime.requests.role_request import compile_role_request

    contract = manifest.get(source_tool_contract.KEY)
    if source_tool_contract.catalog_view(contract):
        restore_annex(journal, command.run_id, materials, manifest)
    body = compile_role_request(
        command.run_id,
        stage,
        profile,
        materials,
        instructions,
        manifest["response_schemas"][stage],
        projection_version=manifest_version(manifest),
        reference_catalog=references,
        prompt_cache_layout=prompt_cache.from_manifest(manifest),
        source_tool_contract=contract,
        messages_tool_policy=tool_policy(manifest, stage),
        story_planning=story_planning.from_manifest(manifest),
        craft_reference=pinned_reference(manifest),
        approved_plan=own_plan["accepted_plan"] if own_plan else None,
        draft=outputs.get("draft"),
    )
    context = dict(
        manifest_ref=run_manifest_ref(command.run_id).model_dump(mode="json"),
        profile_ref=profile_ref.model_dump(mode="json"),
        prompt_ref=prompt_ref.model_dump(mode="json"),
        materials_hash=manifest["materials_hash"],
        compiler_version=COMPILER_VERSION,
        draft_ref=records.get("draft"),
        feedback_ref=None,
        role_input_contract=command.input_contract,
        role_projection_version=manifest["role_projection_version"],
    )
    if own_plan is not None:
        context.update(
            accepted_plan_ref=own_plan["accepted_plan_ref"],
            planning_clearance_ref=own_plan["planning_clearance_ref"],
        )
    if references is not None:
        context[CATALOG_KEY] = references.as_payload()
    selected = (
        own_plan["accepted_plan"]
        if own_plan
        else materials.fixed.plan.model_dump(mode="json")
        if materials.fixed
        else None
    )
    context["accepted_plan_hash"] = digest(selected) if selected is not None else None
    if invocation is None:
        invocation = journal.prepare_initial(command.run_id, stage, body, context)
    saved = journal.request_record(invocation)
    if any(saved["context"].get(key) != value for key, value in context.items()):
        raise ContractError("writing_request_binding_mismatch")
    while True:
        prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
        charged = dict(input=totals["input"] + prior["input"], output=totals["output"] + prior["output"])
        if invocation["status"] == "completed":
            record = journal.output(invocation)
            output = record["output"]
            break
        completion = StageCompletion(journal, invocation)
        raw = gateway.invoke(
            invocation,
            profile,
            limits=command.limits,
            totals=charged,
            guard=guard,
            manifest_snapshot=manifest,
            completion=completion,
        )
        try:
            raw = unwrap(raw, stage, manifest.get("role_projection_version"))
            if isinstance(raw, MaterialRequest):
                completion.persist()
                pause(
                    journal,
                    command,
                    invocation,
                    raw,
                    script_ref=records.get("draft"),
                    script=outputs.get("draft"),
                    totals=totals,
                    prior=prior,
                    profile=profile,
                )
            output = validate_output(
                stage, raw, speaker_labels=materials.speaker_labels, draft=outputs.get("draft")
            )
        except (RoleOutputError, ValidationError, ContractError, RunFailure) as error:
            details = (
                error.details
                if isinstance(error, RoleOutputError)
                else [{"code": getattr(error, "code", "invalid_anchor_choices")}]
            )
            invocation = completion.reject(details=details)
            raise RunFailure(
                getattr(error, "code", "role_output_validation_failed"),
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        break
    if invocation["status"] != "completed":
        record = dict(
            contract="writing-evaluation-output-v1",
            run_id=str(command.run_id),
            stage=stage,
            invocation_id=str(invocation["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
            output=output,
            attempt_index=invocation["attempt_index"],
            parent_invocation_id=str(invocation["parent_invocation_id"])
            if invocation["parent_invocation_id"]
            else None,
            repair_choices=None,
            parent_script_ref=None,
            spoken_view=script_view(invocation["invocation_id"], output, None),
            accepted_plan_ref=own_plan["accepted_plan_ref"] if own_plan is not None else None,
            semantic_acceptance=False,
            production_ready=False,
        )
        invocation = completion.accept(record)
    from podgen.runtime.editorial.turns import attempt_usage

    used = attempt_usage(journal, invocation, profile.output_limit, manifest=manifest)
    return StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        used["input"] + prior["input"],
        used["output"] + prior["output"],
    )
