"""Admit, configure, validate and execute a writing run."""

from dataclasses import dataclass

import podgen.runtime.editorial.drafting as author_material
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.retrieval import RetrievalUnavailable
from podgen.runtime.editorial.budgets import (
    ElapsedBudget,
    attempt_snapshot,
    effective_ceiling,
    effective_cost_limit,
)
from podgen.runtime.editorial.contracts import (
    RunFailure,
    RunLimits,
    WritingRunCommand,
    command_payload,
    run_manifest_ref,
)
from podgen.runtime.editorial.inputs import ResearchMaterials
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.manifest import create_manifest
from podgen.runtime.editorial.outcome import ValidatedOutcome, read_descriptor
from podgen.runtime.editorial.plans import PlanningCheckpoint
from podgen.runtime.editorial.turns import PRODUCTION_RUN_LIMITS
from podgen.runtime.editorial.workflow import VERSION, stage_schema, stages_for
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.compiler import materials_hash
from podgen.writing import (
    plan_editing,
    prompt_cache,
)
from podgen.writing.behavior import PRODUCTION
from podgen.writing.model_references import run_references
from podgen.writing.plan_review_descriptions import schema_version_from_manifest
from podgen.writing.projection_versions import manifest_version
from podgen.writing.reading_audit.registry import from_manifest as audit_from_manifest
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest


def production_command(command, *, frozen_manifest=None):
    if frozen_manifest is not None and frozen_manifest.get("behavior_profile") != PRODUCTION:
        return command
    if command.input_contract != "editorial-role-packets/1" or command.behavior_profile not in (
        None,
        PRODUCTION,
    ):
        return command
    updates = dict(behavior_profile=PRODUCTION)
    if (
        command.plan_mode == "own-plan"
        and command.editorial_parent_run_id is None
        and plan_editing.KEY not in command.model_fields_set
    ):
        updates[plan_editing.KEY] = (
            frozen_manifest["command"].get(plan_editing.KEY)
            if frozen_manifest is not None
            else plan_editing.DIRECT
        )
    if "review_anchor_policy" not in command.model_fields_set:
        updates["review_anchor_policy"] = (
            frozen_manifest["command"].get("review_anchor_policy", "strict")
            if frozen_manifest is not None
            else "bounded-selection-v1"
        )
    if "limits" not in command.model_fields_set:
        updates["limits"] = (
            RunLimits.model_validate(frozen_manifest["command"].get("limits", {}))
            if frozen_manifest is not None
            else RunLimits(**PRODUCTION_RUN_LIMITS)
        )
    resolved = command.model_copy(update=updates)
    return type(command).model_validate(resolved.model_dump(mode="python"))


def _corpus(journal, run, materials, source):
    contract = (
        source_tool_contract.from_manifest(run.manifest)
        if run.resumed
        else run.manifest.get(source_tool_contract.KEY)
    )
    if contract is None:
        return None
    command = run.command
    try:
        from podgen.writing.source_tools import SourceCorpus

        retrieval = contract.get("retrieval")
        index = None
        if retrieval is not None:
            from podgen.runtime.editorial.search import StreamingSearchIndex

            index = StreamingSearchIndex(journal, command.run_id, retrieval, reopen=run.resumed)
        corpus = SourceCorpus(materials, retrieval=retrieval, index=index, defer_indexing=True)
        if contract["version"] == source_tool_contract.CURRENT_RESEARCH_VERSION:
            corpus.material_resolver = source.resolver(command, materials, manifest=run.manifest)
        return corpus
    except (ImportError, RetrievalUnavailable) as error:
        code = "source_search_dependencies_missing" if isinstance(error, ImportError) else str(error)
        journal.status(command.run_id, "needs_attention", code)
        raise RunFailure(code, run_id=command.run_id) from None


def _resume(journal, run, source, guard, recovery, gateway):
    """Recovery and budget checks use one ordered descriptor read under the writing lock."""
    command, manifest = run.command, run.manifest
    recovery.authorize(journal, command, guard=guard)
    if not run.resumed:
        return []
    attempts = attempt_snapshot(journal, command.run_id, manifest=manifest)
    if not recovery.requested:
        from podgen.runtime.editorial.budgets import resume_current
        from podgen.runtime.editorial.profiles import load_profile

        try:
            recovered = resume_current(
                journal,
                command,
                gateway=gateway,
                guard=guard,
                attempts=attempts,
                load_profile=lambda ref, stage: load_profile(
                    source.generation, command.project_id, ArtifactRef.model_validate(ref), stage
                ),
            )
        except (RunFailure, ContractError) as error:
            journal.status(command.run_id, "needs_attention", error.code)
            raise
        if recovered is not None:
            # A reconciliation or a new retry may have changed the charged attempts.
            return attempt_snapshot(journal, command.run_id, manifest=manifest)
    return attempts


def bind(journal, run, materials, source, guard, recovery, factory, options):
    command, manifest = run.command, run.manifest
    corpus = _corpus(journal, run, materials, source)
    gateway = ModelGateway(journal, factory, source_corpus=corpus, **options)
    if corpus is not None:
        corpus.bind_execution(journal.execution, command.run_id)
    budget_attempts = _resume(journal, run, source, guard, recovery, gateway)
    gateway.total_input_ceiling = effective_ceiling(
        journal, command.run_id, manifest=manifest, attempts=budget_attempts
    )
    gateway.cost_limit_microusd = effective_cost_limit(
        journal, command.run_id, manifest=manifest, attempts=budget_attempts
    )
    return gateway


def validate(command, manifest, materials, *, compiler_version):
    if (
        command.input_contract == "editorial-role-packets/1"
        and manifest.get("input_contract") != command.input_contract
    ):
        raise ContractError("role_input_contract_changed")

    prompt_cache.from_manifest(manifest)
    revision_context_from_manifest(manifest)
    audit_from_manifest(manifest)
    plan_review_version = schema_version_from_manifest(manifest)
    if manifest.get("review_workflow") != VERSION:
        raise ContractError("review_workflow_changed")
    if manifest["compiler_version"] != compiler_version:
        raise ContractError("compiler_version_changed")
    if materials_hash(materials.as_payload()) != manifest["materials_hash"]:
        raise Conflict("frozen_materials_changed")
    references = (
        run_references(materials, manifest) if command.input_contract == "editorial-role-packets/1" else None
    )
    for stage in stages_for(command):
        if manifest["response_schemas"][stage] != stage_schema(
            command,
            materials,
            stage,
            references,
            projection_version=manifest_version(manifest),
            plan_review_schema_version=plan_review_version,
        ):
            raise Conflict("role_output_contract_changed")
    from podgen.runtime.editorial.outcome import validate_manifest as validate_revision_manifest

    validate_revision_manifest(manifest)
    return references


class OperationGuard:
    def __init__(self, *, journal, command, materials, checkpoint):
        self.store, self.run_id = journal.execution, command.run_id
        self.checkpoint = checkpoint
        references = (
            [materials.shared_ref]
            if isinstance(materials, ResearchMaterials)
            else [command.author_ref, *(doc.ref for doc in materials.documents)]
        )
        references.extend(
            ref
            for assignment in journal.open_stages.values()
            for ref in (assignment.model, assignment.prompt)
        )
        evaluation = [run_manifest_ref(self.run_id)]
        fixed = getattr(materials, "fixed_ref", None)
        if fixed is not None:
            # Accepted plan clearances are private to the editorial run.
            (evaluation if fixed.record_kind == "tool_execution" else references).append(fixed)
        self.store.admit_sources(
            self.run_id,
            getattr(materials, "runtime_admissions", ()),
            documents=materials.documents,
            generation=references,
            evaluation=evaluation,
        )

    def prepare_tool(self, store, run_id):
        """The bound corpus checks the sources it reads."""
        if store is not self.store or run_id != self.run_id:
            raise Conflict("source_tool_execution_binding_changed")
        self.checkpoint()

    def __call__(self):
        self.checkpoint()
        self.store.authorize_inputs(self.run_id)
        self.checkpoint()


def recovery_hint(code):
    from podgen.retrieval.recovery import hint

    message = hint(code)
    if message is not None:
        return message
    return {
        "technical_recovery_limit_exhausted": "Две технические замены этой стадии уже использованы. Все ответы, обращения к источникам и неизвестный расход сохранены; новая генерация не отправлена.",
        "run_token_budget_exceeded": "Общий токенный лимит исчерпан до отправки. Для доказанного превышения общего input доступен resume --retry-total-input-budget UUID --max-total-input-tokens N. Остальные лимиты сохраняются.",
        "editorial_needs_material": "Отзыв сохранён; для правки требуются дополнительные источники. Генерация правки не отправлена.",
        "contradictory_editorial_decision": "Отзыв сохранён, но решение не согласуется с правками или вопросами. Требуется явное редакционное решение.",
    }.get(code)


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
        from podgen.runtime.editorial.outcome import outcome_result

        return cls(outcome_result(validated.outcome, command), validated)


def _terminal(journal, command, manifest, materials):
    terminal = None
    if author_material.offered("draft", manifest.get("role_projection_version")):
        from podgen.writing.author_reply import verify_pin

        verify_pin(manifest, materials().speaker_labels)
        terminal = author_material.saved_result(journal, command)
    if command.planning_parent_run_id is not None:
        from podgen.runtime.editorial.plans import verify

        verify(journal, command, manifest, materials())
    if command.editorial_parent_run_id is not None:
        from podgen.runtime.editorial.outcome import verify

        verify(journal, command, manifest, materials())
    if terminal is None:
        validated = read_descriptor(journal, command.run_id)
        if validated is not None:
            return FinishedRun.reviewed(command, validated)
    return FinishedRun(terminal) if terminal is not None else None


def admit(journal, command, source, recovery, *, stop_after_plan, max_elapsed_seconds):
    existing = journal.run(command.run_id)
    if max_elapsed_seconds is not None and not existing:
        raise ContractError("elapsed_extension_requires_existing_run")
    manifest = journal.manifest(command.run_id) if existing else None
    if manifest and ("fact_review_experiment" in manifest or "fact_scope_comparison" in manifest):
        raise ContractError("standalone_fact_experiment_requires_its_runner")
    command = production_command(command, frozen_manifest=manifest)
    checkpoint = PlanningCheckpoint(command.run_id)

    # Validate one material set for this invocation, including on resume.
    loaded = None

    def materials():
        nonlocal loaded
        if loaded is None:
            loaded = source.load(command)
        return loaded

    if existing:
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
    elif recovery.requested:
        raise RunFailure("credit_refusal_retry_not_eligible", run_id=command.run_id)
    if not existing:
        manifest = create_manifest(
            source.repo, source.generation, command, journal, materials(), assignments=journal.open_stages
        )
        elapsed_budget = ElapsedBudget.load(journal, manifest)
    return AdmittedRun(command, manifest, materials(), checkpoint, elapsed_budget, bool(existing))


def prepare(source, command):
    """Pin native inputs/instructions/profiles without counting or generating."""

    if command.actor_id != source.repo.actor_id:
        raise AccessDenied()
    journal = WritingJournal(source.repo, command.project_id)
    with journal.lock(command.run_id):
        existing = journal.run(command.run_id)
        frozen = journal.manifest(command.run_id) if existing else None
        command = production_command(command, frozen_manifest=frozen)
        if existing:
            if existing["input_fingerprint"] != digest(command_payload(command)):
                raise Conflict("run_id_reused_with_different_input")
            return frozen
        materials = source.load(command)
        return create_manifest(source.repo, source.generation, command, journal, materials)
