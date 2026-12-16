"""Frozen writing runs with versioned review workflows and immutable script bindings."""

from datetime import datetime, timezone

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.repository import Repository
from podgen.writing.materials import load_author_materials

from . import author_material, run_admission, run_gateway, run_validation
from .compiler import COMPILER_VERSION
from .contracts import STAGES, RunFailure, WritingRunCommand, command_payload
from .journal import EvaluationJournal
from .manifest import create_manifest
from .planning import execute_planning
from .planning_checkpoint import result as plan_ready_result
from .reading_workflow import independent
from .recovery import RecoveryRequest
from .run_materials import RunMaterials
from .stage import execute_stage


class WritingEvaluation:
    def __init__(
        self,
        repo,
        provider_factory,
        *,
        gateway_options=None,
        materials_loader=load_author_materials,
        legacy_offline_transport=None,
        material_acquirer=None,
    ):
        self.repo, self.provider_factory = repo, provider_factory
        self.legacy_offline_transport = legacy_offline_transport
        self.gateway_options = gateway_options or {}
        self.generation = Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")
        self.materials = RunMaterials(repo, self.generation, materials_loader, material_acquirer)

    def material_resolver(self, command, materials, *, manifest=None):
        return self.materials.resolver(command, materials, manifest=manifest)

    def prepare(self, command):
        """Pin native inputs/instructions/profiles without counting or generating."""

        from .run_configuration import production_command

        if command.actor_id != self.repo.actor_id:
            raise AccessDenied()
        journal = EvaluationJournal(self.repo, command.project_id)
        with journal.lock(command.run_id):
            existing = journal.run(command.run_id)
            frozen = journal.manifest(command.run_id) if existing else None
            command = production_command(command, frozen_manifest=frozen)
            if existing:
                if existing["input_fingerprint"] != digest(command_payload(command)):
                    raise Conflict("run_id_reused_with_different_input")
                return frozen
            materials = self.materials.load(command)
            return create_manifest(self.repo, self.generation, command, journal, materials)

    def run(
        self,
        command: WritingRunCommand,
        *,
        repair_review_anchors=False,
        retry_credit_refusal=None,
        repair_plan_targets=None,
        retry_input_budget=None,
        max_visible_bytes=None,
        max_input_tokens=None,
        retry_total_input_budget=None,
        max_total_input_tokens=None,
        max_total_usd=None,
        readmit_reading=None,
        max_elapsed_seconds=None,
        stop_after_plan=False,
    ):
        if command.actor_id != self.repo.actor_id:
            raise AccessDenied()
        if stop_after_plan and command.plan_mode != "own-plan":
            raise ContractError("stop_after_plan_requires_own_plan")
        if stop_after_plan and command.editorial_parent_run_id is not None:
            raise ContractError("editorial_continuation_has_no_planning")
        journal = EvaluationJournal(self.repo, command.project_id)
        with journal.lock(command.run_id):
            source = self.materials
            recovery = RecoveryRequest(
                credit_target=retry_credit_refusal,
                plan_target=repair_plan_targets,
                budget_target=retry_input_budget,
                total_input_target=retry_total_input_budget,
                readmission_target=readmit_reading,
                max_visible_bytes=max_visible_bytes,
                max_input_tokens=max_input_tokens,
                max_total_input_tokens=max_total_input_tokens,
                max_total_usd=max_total_usd,
            )
            # One bounded admission read. Remote bytes and writes terminate it.
            with journal.read_operation():
                run = run_admission.admit(
                    journal,
                    command,
                    source,
                    recovery,
                    stop_after_plan=stop_after_plan,
                    max_elapsed_seconds=max_elapsed_seconds,
                    allow_legacy=self.legacy_offline_transport is not None,
                )
            if isinstance(run, run_admission.FinishedRun):
                return run.result
            command, manifest, materials = run.command, run.manifest, run.materials
            checkpoint, elapsed_budget = run.checkpoint, run.elapsed
            references = run_validation.validate(
                command, manifest, materials, compiler_version=COMPILER_VERSION
            )
            factory = (
                (lambda _: self.legacy_offline_transport)
                if command.input_contract == "legacy-author-materials/1"
                else self.provider_factory
            )

            def checkpoint_guard():
                now = datetime.now(timezone.utc)
                elapsed_budget.check(checkpoint, now)

            from .operation_guard import OperationGuard

            guard = OperationGuard(
                generation=self.generation,
                journal=journal,
                command=command,
                manifest=manifest,
                materials=materials,
                loader=source.load,
                checkpoint=checkpoint_guard,
            )

            if guard.supports_publication_snapshot:
                materials = materials.for_execution(journal.execution, command.run_id)

            gateway = run_gateway.bind(
                journal, run, materials, source, guard, recovery, factory, self.gateway_options
            )
            totals = dict(
                manifest.get("editorial_continuation", {}).get("inherited_usage", {"input": 0, "output": 0})
            )
            if not stop_after_plan:
                checkpoint.mark(journal, "resumed", datetime.now(timezone.utc))
            journal.status(command.run_id, "running")
            return self._execute(
                journal,
                run,
                materials,
                references,
                guard,
                gateway,
                totals,
                stop_after_plan=stop_after_plan,
                repair_review_anchors=repair_review_anchors,
            )

    def _execute(
        self,
        journal,
        run,
        materials,
        references,
        guard,
        gateway,
        totals,
        *,
        stop_after_plan,
        repair_review_anchors,
    ):
        command, manifest, checkpoint = run.command, run.manifest, run.checkpoint
        outputs, records = {}, {}
        try:
            own_plan = None
            if command.editorial_parent_run_id is not None:
                from .editorial_continuation.source import own_plan as inherited_plan

                own_plan = inherited_plan(journal, manifest)
            elif command.plan_mode == "own-plan":
                own_plan = execute_planning(
                    journal=journal,
                    gateway=gateway,
                    generation=self.generation,
                    command=command,
                    manifest=manifest,
                    materials=materials,
                    references=references,
                    outputs=outputs,
                    records=records,
                    totals=totals,
                    guard=guard,
                )
                if stop_after_plan:
                    checkpoint.mark(journal, "paused", datetime.now(timezone.utc))
                    journal.status(command.run_id, "plan_ready")
                    return plan_ready_result(command, own_plan, totals)
            if independent(command):
                from .reading_cycle import execute_reading_cycle
                from .reading_outcome import outcome_result

                outcome = execute_reading_cycle(
                    journal=journal,
                    gateway=gateway,
                    generation=self.generation,
                    command=command,
                    manifest=manifest,
                    materials=materials,
                    outputs=outputs,
                    records=records,
                    totals=totals,
                    guard=guard,
                    own_plan=own_plan,
                    repair_review_anchors=repair_review_anchors
                    or command.review_anchor_policy == "bounded-selection-v1",
                )
                result = outcome_result(outcome, command)
                journal.status(command.run_id, result["status"], result["failure_code"])
                return result
            finalization = None
            for stage in STAGES:
                guard()
                if stage == "revise" and command.input_contract == "editorial-role-packets/1":
                    from .finalization import finalization_view, finalize_keep, review_action

                    if review_action(outputs["review"]) == "keep":
                        ref, record = finalize_keep(journal, command, outputs, records)
                        records["revise"] = ref.model_dump(mode="json")
                        finalization = finalization_view(record, ref)
                        break
                result = execute_stage(
                    stage,
                    journal=journal,
                    gateway=gateway,
                    generation=self.generation,
                    command=command,
                    manifest=manifest,
                    materials=materials,
                    outputs=outputs,
                    records=records,
                    totals=totals,
                    guard=guard,
                    own_plan=own_plan,
                    repair_review_anchors=(
                        repair_review_anchors or command.review_anchor_policy == "bounded-selection-v1"
                    ),
                )
                outputs[stage] = result.output
                records[stage] = result.ref.model_dump(mode="json")
                totals["input"] += result.input_tokens
                totals["output"] += result.output_tokens_or_reservation
            journal.status(command.run_id, "completed_unaccepted")
        except author_material.NeedsWritingMaterial as stop:
            journal.status(command.run_id, stop.result["status"], stop.result["failure_code"])
            return stop.result
        except (RunFailure, ContractError) as error:
            journal.status(command.run_id, "needs_attention", error.code)
            raise
        result = dict(
            run_id=str(command.run_id),
            case_id=command.case_id,
            status="completed_unaccepted",
            output_refs=records,
            semantic_acceptance=False,
            production_ready=False,
            token_usage_or_reservation=totals,
        )

        if finalization is not None:
            result["finalization"] = finalization
        return result
