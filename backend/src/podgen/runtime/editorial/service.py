"""Frozen writing runs with versioned review workflows and immutable script bindings."""

from datetime import datetime, timezone

import podgen.runtime.editorial.drafting as author_material
import podgen.runtime.editorial.run as run_admission
import podgen.runtime.editorial.run as run_gateway
import podgen.runtime.editorial.run as run_preparation
import podgen.runtime.editorial.run as run_validation
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.read_authorization import read_operation
from podgen.runtime.editorial.budgets import RecoveryRequest
from podgen.runtime.editorial.inputs import RunMaterials
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.planning import execute_planning
from podgen.runtime.editorial.plans import result as plan_ready_result
from podgen.runtime.requests.compiler import COMPILER_VERSION

from .contracts import RunFailure, WritingRunCommand


class WritingService:
    def __init__(
        self,
        repo,
        provider_factory,
        *,
        gateway_options=None,
        material_acquirer=None,
    ):
        self.repo, self.provider_factory = repo, provider_factory
        self.gateway_options = gateway_options or {}
        self.generation = repo
        self.materials = RunMaterials(repo, self.generation, material_acquirer)

    def material_resolver(self, command, materials, *, manifest=None):
        return self.materials.resolver(command, materials, manifest=manifest)

    def prepare(self, command):
        return run_preparation.prepare(self.materials, command)

    def run(
        self,
        command: WritingRunCommand,
        *,
        retry_total_input_budget=None,
        max_total_input_tokens=None,
        max_total_usd=None,
        max_elapsed_seconds=None,
        stop_after_plan=False,
    ):
        """Standalone operator options are resolved before entering production."""
        recovery = RecoveryRequest(
            total_input_target=retry_total_input_budget,
            max_total_input_tokens=max_total_input_tokens,
            max_total_usd=max_total_usd,
        )
        return self.execute(
            command,
            recovery=recovery,
            max_elapsed_seconds=max_elapsed_seconds,
            stop_after_plan=stop_after_plan,
        ).result

    def execute(
        self,
        command: WritingRunCommand,
        *,
        recovery: RecoveryRequest | None = None,
        max_elapsed_seconds=None,
        stop_after_plan=False,
    ) -> run_admission.FinishedRun:
        recovery = recovery or RecoveryRequest()
        if command.actor_id != self.repo.actor_id:
            raise AccessDenied()
        if stop_after_plan and command.plan_mode != "own-plan":
            raise ContractError("stop_after_plan_requires_own_plan")
        if stop_after_plan and command.editorial_parent_run_id is not None:
            raise ContractError("editorial_continuation_has_no_planning")
        journal = WritingJournal(self.repo, command.project_id)
        with journal.lock(command.run_id):
            source = self.materials
            # One bounded admission read. Remote bytes and writes terminate it.
            with read_operation(self.repo, self.generation):
                run = run_admission.admit(
                    journal,
                    command,
                    source,
                    recovery,
                    stop_after_plan=stop_after_plan,
                    max_elapsed_seconds=max_elapsed_seconds,
                )
            if isinstance(run, run_admission.FinishedRun):
                return run
            command, manifest, materials = run.command, run.manifest, run.materials
            checkpoint, elapsed_budget = run.checkpoint, run.elapsed
            references = run_validation.validate(
                command, manifest, materials, compiler_version=COMPILER_VERSION
            )
            factory = self.provider_factory

            def checkpoint_guard():
                now = datetime.now(timezone.utc)
                elapsed_budget.check(checkpoint, now)

            from podgen.runtime.editorial.run import OperationGuard

            guard = OperationGuard(
                journal=journal,
                command=command,
                materials=materials,
                checkpoint=checkpoint_guard,
            )

            from podgen.runtime.editorial.inputs import ResearchMaterials

            if isinstance(materials, ResearchMaterials):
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
    ):
        command, manifest, checkpoint = run.command, run.manifest, run.checkpoint
        outputs, records = {}, {}
        try:
            own_plan = None
            if command.editorial_parent_run_id is not None:
                from podgen.runtime.editorial.outcome import own_plan as inherited_plan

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
                    return run_admission.FinishedRun(plan_ready_result(command, own_plan, totals))
            from podgen.runtime.editorial.reading import execute_reading_cycle

            validated = execute_reading_cycle(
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
                repair_review_references=command.review_anchor_policy == "bounded-selection-v1",
            )
            finished = run_admission.FinishedRun.reviewed(command, validated)
            journal.status(command.run_id, finished.result["status"], finished.result["failure_code"])
            return finished
        except author_material.NeedsWritingMaterial as stop:
            journal.status(command.run_id, stop.result["status"], stop.result["failure_code"])
            return run_admission.FinishedRun(stop.result)
        except (RunFailure, ContractError) as error:
            journal.status(command.run_id, "needs_attention", error.code)
            raise
