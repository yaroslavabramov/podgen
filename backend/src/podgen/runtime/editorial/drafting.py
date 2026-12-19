"""The draft stage, writer material requests and script versions."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from uuid import UUID, uuid5

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.step import StageResult
from podgen.runtime.editorial.turns import (
    attempt_usage,
    commission_invocation,
    request_payload,
)
from podgen.runtime.editorial.workflow import RoleOutputError, base_stage, load_unique_json, validate_output
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.compiler import COMPILER_VERSION
from podgen.runtime.requests.role_request import compile_role_request
from podgen.writing import prompt_cache, story_planning
from podgen.writing.author_reply import MaterialRequest, offered
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.projection_versions import manifest_version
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
    return result(journal.read(ref))


@dataclass(frozen=True)
class ReviewedScript:
    ref: dict
    script: dict
    reports: dict[str, "StageResult"]

    def records(self, script_ref, reading_refs):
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
        revision = journal.invocation(run_id, rewrite_stage)
        if revision is None or revision["status"] != "completed":
            raise Conflict("audit_native_revision_missing")
        record = journal.output(revision)
        prior_ref = RuntimeRef.model_validate(record["reading_refs"][role])
        previous, prior = journal.read_many([RuntimeRef.model_validate(record["script_ref"]), prior_ref])
        writer = request_payload(journal.request(commission_invocation(journal, revision)))
        prior_run = UUID(prior["run_id"])
        prior_manifest = manifest if prior_run == run_id else journal.manifest(prior_run)
    else:
        record = active.result.record
        previous, writer, prior_manifest = active.source.script, active.writer, manifest
        report = active.source.reports[role]
        prior, prior_ref = report.record, report.ref
    return PreviousReading(record, previous["output"], writer, prior, prior_ref, prior_manifest)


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


def material_handler(journal, command, manifest, *, script_ref, script, totals, terminal_cut=False):
    """Pause the run when the writer asks for material instead of returning a script."""

    def handle(invocation, raw, prior, profile, pending):
        raw = unwrap(raw, invocation["stage"], manifest.get("role_projection_version"))
        if not isinstance(raw, MaterialRequest):
            return raw
        if terminal_cut:
            raise ValueError("terminal_cut_requires_delete_or_decline")
        if pending is not None:
            pending.commit()
        pause(
            journal,
            command,
            invocation,
            raw,
            script_ref=script_ref,
            script=script,
            totals=totals,
            prior=prior,
            profile=profile,
        )

    return handle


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
    from podgen.runtime.editorial import step

    if stage != "draft":
        raise ContractError("unknown_writing_stage")
    references = run_references(materials, manifest)
    selected = (
        own_plan["accepted_plan"]
        if own_plan
        else materials.fixed.plan.model_dump(mode="json")
        if materials.fixed
        else None
    )
    context = dict(
        manifest_ref=run_manifest_ref(command.run_id).model_dump(mode="json"),
        profile_ref=command.writer_profile_ref.model_dump(mode="json"),
        prompt_ref=manifest["prompt_refs"][stage],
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
    context["accepted_plan_hash"] = digest(selected) if selected is not None else None

    def request(profile, instructions):
        from podgen.runtime.editorial.plans import restore as restore_annex

        contract = manifest.get(source_tool_contract.KEY)
        if source_tool_contract.catalog_view(contract):
            restore_annex(journal, command.run_id, materials, manifest)
        return compile_role_request(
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

    def parse(invocation, raw):
        output = validate_output(
            stage, raw, speaker_labels=materials.speaker_labels, draft=outputs.get("draft")
        )
        return dict(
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

    result, _, _ = step.run(
        step.RoleStep(
            stage,
            command.writer_profile_ref,
            manifest["prompt_refs"][stage],
            request,
            lambda: context,
            parse,
            material=material_handler(
                journal,
                command,
                manifest,
                script_ref=records.get("draft"),
                script=outputs.get("draft"),
                totals=totals,
            ),
        ),
        journal=journal,
        gateway=gateway,
        generation=generation,
        command=command,
        manifest=manifest,
        totals=totals,
        guard=guard,
    )
    return result
