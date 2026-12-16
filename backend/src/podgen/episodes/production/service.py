"""One concrete production sequence. Child services retain execution and recovery ownership."""

import asyncio
import time
from uuid import UUID, uuid5

from podgen.domain.dispatch import DispatchStopped
from podgen.domain.errors import Conflict, ContractError
from podgen.research.materials.preparation import CompleteResearchPreparation, prepare_complete_materials
from podgen.runtime.evaluation import episode_editorial_policy
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.material_handoff import MaterialPending
from podgen.runtime.evaluation.service import WritingEvaluation

from . import audio, budget_recovery, material_requests, recognition, research, writing
from .contracts import ProductionConfig
from .control import ProductionPaused, ProductionSuperseded, bind
from .journal import ProductionJournal
from .progress import Checkpoint, EpisodeProgress
from .topic import assignment, initial_research_id

# One local rewrite with both rechecks used about 170k input and 19k output tokens on a 30-minute episode.
FINAL_REPAIR_INPUT_TOKENS = 600000
FINAL_REPAIR_OUTPUT_TOKENS = 60000


class EpisodeProduction:
    def __init__(
        self,
        repo,
        project,
        run_id,
        *,
        research_provider,
        model_provider,
        audio_transport,
        acquire=None,
        sleep=time.sleep,
        recognition_transport=None,
        line_client=None,
        exa_client=None,
        delivery_guard=None,
    ):
        self.journal = ProductionJournal(repo, project, run_id, delivery_guard=delivery_guard)
        self.research_provider, self.audio_transport = research_provider, audio_transport
        self.recognition_transport = recognition_transport
        self.writer = WritingEvaluation(repo, model_provider, material_acquirer=acquire)
        self.acquire, self.sleep = acquire, sleep
        # Test transports replace only the provider selected by the saved commission.
        self.line_client = line_client
        self.exa_client = exa_client
        self.repo, self.project = repo, project

    @property
    def progress(self) -> Checkpoint:
        return self.state.data

    def _save(self, phase, status="running"):
        self.phase = phase
        return self.journal.transition(self.epoch, self.progress, phase, status)

    def _research(self, run_id, phase):
        state = research.advance_job(
            self.journal,
            self.config,
            self.progress,
            run_id,
            self.research_provider,
            on_reserve=lambda: self._save(phase),
            exa_factory=lambda child, profile: research.exa_agent(
                child,
                profile,
                self.writer.materials,
                self.progress,
                lambda: self.journal.check_dispatch(self.epoch),
                self.exa_client,
            ),
            line=lambda child, approval: research.run_line(
                child,
                self.writer,
                self.progress,
                approval,
                lambda: self.journal.check_dispatch(self.epoch),
                client=self.line_client,
                sleep=self.sleep,
            ),
        )
        self.progress["research_status"] = {
            key: state.get(key) for key in ("run_id", "state", "provider_job_id")
        }
        if state["state"] != "completed":
            return self._save(phase, "waiting")
        return None

    def _materials(self):
        research_id = initial_research_id(self.config)
        config = CompleteResearchPreparation(
            operation_id=uuid5(self.config.run_id, "materials/1"),
            research_run_id=research_id,
            acquisition=self.config.settings.acquisition,
            assignment=assignment(self.config),
        )
        options = dict(acquire=self.acquire) if self.acquire is not None else {}
        if self.progress.get("source_loader"):
            options["acquire"] = research.source_loader(
                self.journal,
                self.progress["source_loader"],
                research_id,
                self.exa_client,
                lambda: self.journal.check_dispatch(self.epoch),
                self.acquire,
            )
        ref = asyncio.run(prepare_complete_materials(self.repo, self.project, config, **options))
        self.progress["materials_ref"] = ref.model_dump(mode="json")
        self._save("writing")

    def _writing(self):
        journal = EvaluationJournal(self.repo, self.project)
        run_id = self.state.current
        if run_id is None:
            command = writing.command(self.config, journal, self.progress)
            self.state.register(command)
            self._save("writing")  # The child identity is durable before its first paid action.
        elif run_id in self.progress.get("writing_commands", {}):
            # Admission checks the immutable fingerprint under the writing lock.
            command = self.state.pending_command()
        else:
            # Older episode checkpoints did not store the original command.
            command = writing.saved_command(self.repo, self.project, UUID(run_id))
        try:
            finished = self.writer.execute(command)
            result = finished.result
        except MaterialPending as pending:
            if pending.run_id != command.run_id:
                raise Conflict("episode_writing_run_changed") from None
            if command.editorial_terminal_cut:
                raise ContractError("terminal_editorial_cut_requires_saved_material") from None
            last = command.max_script_revisions + 1
            if command.episode_editorial_policy is not None and pending.stage in {
                f"revise-{last}",
                f"reader-review-{last}",
                f"fact-review-{last}",
            }:
                raise ContractError(episode_editorial_policy.LOCAL_REPAIR_REQUIRES_MATERIAL) from None
            self.progress["pending_research_run_id"] = str(pending.research_child())
            self._save("research_handoff")
            return
        except RunFailure as error:
            if error.code == "terminal_editorial_cut_declined":
                raise ContractError(error.code) from None
            raise
        used = self.state.complete(
            command.run_id, result, writing.completed_revisions(journal, command.run_id, result)
        )
        from .editorial_recovery import revision_allowance

        fresh = command.episode_editorial_policy is not None
        allowance = (
            episode_editorial_policy.ORDINARY_PASSES + 1 if fresh else revision_allowance(self.progress)
        )
        if used > allowance:
            raise ContractError("episode_revision_allowance_exhausted")
        if result.get("review_status") == "keep":
            if finished.validated is None or finished.validated.outcome["status"] != "keep":
                raise ContractError("episode_native_keep_outcome_missing")
            self.progress["outcome_ref"] = result["outcome_ref"]
            self._save("audio")
            return finished.validated
        if not fresh and allowance == 2 and self._final_local_repair(journal, command):
            return
        if fresh:
            stage = f"revise-{command.max_script_revisions + 1}"
            if result.get("stage") == stage or stage in result.get("output_refs", {}):
                raise ContractError(
                    episode_editorial_policy.LOCAL_REPAIR_REQUIRES_MATERIAL
                    if result.get("review_status") == "needs_material"
                    else episode_editorial_policy.LOCAL_REPAIR_EXHAUSTED
                )
        if command.editorial_terminal_cut:
            raise ContractError(result["failure_code"])
        questions, script = material_requests.material_questions(journal, result)
        if not questions:
            raise ContractError(result.get("failure_code") or "episode_writing_not_kept")
        self.state.request_materials(questions, script)
        self._save("terminal_materials")

    def _final_local_repair(self, journal, command):
        """Continue once when both readings left only late, local findings in the last allowed round."""
        from podgen.runtime.evaluation.final_local_repair import eligible

        if self.progress.get("final_local_repair_run_id") or not eligible(journal, command.run_id):
            return False
        from podgen.runtime.evaluation.editorial_continuation.source import build_command

        repair = build_command(
            journal,
            command.run_id,
            additional_input=FINAL_REPAIR_INPUT_TOKENS,
            additional_output=FINAL_REPAIR_OUTPUT_TOKENS,
        )
        self.progress["final_local_repair_run_id"] = self.state.register(repair)
        self._save("writing")  # The repair identity is durable before its first paid action.
        return True

    def _terminal_materials(self):
        index = self.progress["material_question_index"]
        questions = self.progress["material_questions"]
        if index == len(questions):
            self.state.finish_materials()
            self._save("writing")
            return None

        bound = any(question.get("contract") == material_requests.VERSION for question in questions)
        question = questions[index] if bound else research.terminal_question(questions[index:])
        result = research.resolve_terminal(
            self.journal,
            self.writer,
            self.progress,
            question,
            guard=lambda: self.journal.check_dispatch(self.epoch),
        )
        if result.get("status") == "pending":
            waiting = self._research(UUID(result["child_run_id"]), "terminal_materials")
            if waiting is not None:
                return waiting
            result = research.resolve_terminal(
                self.journal,
                self.writer,
                self.progress,
                question,
                guard=lambda: self.journal.check_dispatch(self.epoch),
            )
        self.state.record_answer(result, bound=bound)
        if result.get("status") != "resolved":
            if bound:
                self._save("terminal_materials")
            raise ContractError("episode_terminal_research_unresolved")
        self._save("terminal_materials")
        return None

    def run(
        self,
        *,
        wait=True,
        poll_seconds=15,
        resume_revision=None,
        budget_extension: budget_recovery.Extension | None = None,
        recognition_retry: recognition.Retry | None = None,
    ):
        with self.journal.lock():
            if budget_extension is not None:
                row = self.journal.read()
                resume_revision = budget_extension.expected_revision
                if row["revision"] != resume_revision:
                    raise Conflict("episode_changed_reload_before_action")
                budget_recovery.authorize(self.journal, row, budget_extension)
            elif resume_revision is None:
                row = self.journal.read()
                if row["status"] in ("assembled", "accepted"):
                    return row
                if row["desired_state"] == "paused":
                    return self.journal.transition(row["epoch"], row["progress"], row["phase"], "paused")
            row = self.journal.claim(resume_revision=resume_revision)
            if row["status"] in ("assembled", "accepted"):
                return row
            self.config = ProductionConfig.model_validate(row["configuration"])
            self.epoch, self.phase = row["epoch"], row["phase"]
            self.state = EpisodeProgress(row["progress"])
            self.progress.pop("error_code", None)
            self.progress.pop(budget_recovery.SUMMARY, None)
            validated = None
            with bind(self.journal, self.epoch):
                try:
                    while True:
                        self.journal.check_dispatch(self.epoch)
                        waiting = None
                        if self.phase == "research":
                            waiting = self._research(initial_research_id(self.config), "research")
                            if waiting is None:
                                self._save("materials")
                        elif self.phase == "materials":
                            self._materials()
                        elif self.phase == "writing":
                            validated = self._writing()
                        elif self.phase == "research_handoff":
                            waiting = self._research(
                                UUID(self.progress["pending_research_run_id"]), "research_handoff"
                            )
                            if waiting is None:
                                self._save("writing")
                        elif self.phase == "terminal_materials":
                            waiting = self._terminal_materials()
                        elif self.phase == "audio":
                            _, _, ref, verification = audio.render(
                                self.journal,
                                self.config,
                                self.progress,
                                self.audio_transport,
                                self.recognition_transport,
                                recognition_retry=recognition_retry,
                                validated=validated,
                            )
                            self.progress["assembly_ref"] = ref
                            if verification is not None:
                                self.progress["audio_verification"] = verification
                            return self._save("assembled", "assembled")
                        else:
                            raise ContractError("episode_unknown_phase")
                        if waiting is not None:
                            if not wait:
                                return waiting
                            self.sleep(poll_seconds)
                except ProductionPaused:
                    return self._save(self.phase, "paused")
                except ProductionSuperseded:
                    return self.journal.read()
                except DispatchStopped:
                    # The queue owns this interruption. Do not advance an obsolete head.
                    raise
                except Exception as error:
                    self.progress["error_code"] = getattr(error, "code", type(error).__name__)
                    try:
                        if snapshot := budget_recovery.summary(
                            self.journal, dict(phase=self.phase, progress=self.progress)
                        ):
                            self.progress[budget_recovery.SUMMARY] = snapshot
                    finally:
                        self._save(self.phase, "needs_attention")
                    raise
