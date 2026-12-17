"""Resolve a locked writing run. Finished runs cannot create recovery actions."""

from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.requests.compiler import materials_hash

from . import author_material
from .completion import completed_result
from .contracts import STAGES, RunFailure, WritingRunCommand, command_payload
from .elapsed_budget import ElapsedBudget
from .manifest import create_manifest
from .planning_checkpoint import PlanningCheckpoint
from .reading_validation import ValidatedOutcome, read_descriptor
from .reading_workflow import independent
from .run_configuration import production_command


@dataclass(frozen=True)
class AdmittedRun:
    command: WritingRunCommand
    manifest: dict
    materials: object
    checkpoint: PlanningCheckpoint
    elapsed: ElapsedBudget
    resumed: bool


@dataclass(frozen=True)
class FinishedRun:
    """Persist the summary only. The active caller can consume the committed proof."""

    result: dict
    validated: ValidatedOutcome | None = None

    @classmethod
    def reviewed(cls, command, validated):
        from .reading_outcome import outcome_result

        return cls(outcome_result(validated.outcome, command), validated)


def _terminal(journal, command, manifest, materials):
    terminal = None
    if author_material.offered("draft", manifest.get("role_projection_version")):
        from podgen.writing.author_reply import verify_pin

        verify_pin(manifest, materials().speaker_labels)
        terminal = author_material.saved_result(journal, command)
    if command.planning_parent_run_id is not None:
        from .planning_continuation.source import verify

        verify(journal, command, manifest, materials())
    if command.editorial_parent_run_id is not None:
        from .editorial_continuation.source import verify

        verify(journal, command, manifest, materials())
    if terminal is None and independent(command):
        validated = read_descriptor(journal, command.run_id)
        if validated is not None:
            return FinishedRun.reviewed(command, validated)
    return FinishedRun(terminal) if terminal is not None else None


def _completed(journal, command, existing):
    saved = journal.attempts_many(command.run_id, STAGES)
    if command.input_contract == "editorial-role-packets/1":
        from .finalization import read_finalization

        if read_finalization(journal, command.run_id) is not None:
            return True
    return existing["status"] == "completed_unaccepted" or all(
        rows and rows[-1]["status"] == "completed" for rows in saved.values()
    )


def admit(journal, command, source, recovery, *, stop_after_plan, max_elapsed_seconds, allow_legacy):
    existing = journal.run(command.run_id)
    if max_elapsed_seconds is not None and not existing:
        raise ContractError("elapsed_extension_requires_existing_run")
    manifest = journal.manifest(command.run_id) if existing else None
    if manifest and ("fact_review_experiment" in manifest or "fact_scope_comparison" in manifest):
        raise ContractError("standalone_fact_experiment_requires_its_runner")
    command = production_command(command, frozen_manifest=manifest)
    checkpoint = PlanningCheckpoint(command.run_id)

    # Share only the synchronous admission read. OperationGuard reloads at later boundaries.
    loaded = None

    def materials():
        nonlocal loaded
        if loaded is None:
            loaded = source.load(command)
        return loaded

    if existing:
        historical = manifest["command"]
        if "input_contract" not in historical and "input_contract" not in command.model_fields_set:
            command = command.model_copy(update={"input_contract": "legacy-author-materials/1"})
        if "review_mode" not in historical and "review_mode" not in command.model_fields_set:
            command = command.model_copy(update={"review_mode": "informed-v1"})
        if existing["input_fingerprint"] != digest(command_payload(command)):
            raise Conflict("run_id_reused_with_different_input")

        if command.input_contract == "editorial-role-packets/1":
            from podgen.writing.research_materials.pinning import validate as validate_research

            validate_research(materials(), manifest)
        if command.plan_mode == "own-plan":
            checkpoint = PlanningCheckpoint.load(journal, command.run_id)
            if stop_after_plan and (checkpoint.resumed or journal.invocation(command.run_id, "draft")):
                raise Conflict("planning_checkpoint_already_passed")
        elapsed_budget = ElapsedBudget.load(journal, manifest, requested=max_elapsed_seconds)
        terminal = _terminal(journal, command, manifest, materials)
        if terminal is not None:
            if materials_hash(materials().as_payload()) != manifest["materials_hash"]:
                raise Conflict("frozen_materials_changed")
            recovery.check_completed(journal, command)
            journal.status(command.run_id, terminal.result["status"], terminal.result["failure_code"])
            return terminal
        if _completed(journal, command, existing):
            recovery.check_completed(journal, command)
            result = completed_result(source.generation, journal, command, manifest)
            if existing["status"] != "completed_unaccepted":
                journal.status(command.run_id, "completed_unaccepted")
            return FinishedRun(result)
    elif recovery.requested:
        raise RunFailure("credit_refusal_retry_not_eligible", run_id=command.run_id)
    if command.input_contract == "legacy-author-materials/1" and not allow_legacy:
        raise ContractError("legacy_outbound_disabled_start_compact_run")
    if not existing:
        manifest = create_manifest(
            source.repo, source.generation, command, journal, materials(), assignments=journal.open_stages
        )
        elapsed_budget = ElapsedBudget.load(journal, manifest)
    return AdmittedRun(command, manifest, materials(), checkpoint, elapsed_budget, bool(existing))
