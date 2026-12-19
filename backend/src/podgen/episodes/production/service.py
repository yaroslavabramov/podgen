"""One concrete production sequence. Child services retain execution and recovery ownership."""

import asyncio
import time
from uuid import UUID, uuid5

import podgen.runtime.editorial.workflow as episode_editorial_policy
from podgen.domain.dispatch import DispatchStopped
from podgen.domain.errors import Conflict, ContractError
from podgen.research.materials.preparation import CompleteResearchPreparation, prepare_complete_materials
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.service import WritingService

from . import audio, budget_recovery, material_requests, recognition, research, short_script, writing
from .contracts import ProductionConfig
from .control import ProductionPaused, ProductionSuperseded, bind
from .journal import ProductionJournal
from .progress import Checkpoint, EpisodeProgress
from .topic import assignment, initial_research_id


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
        self.writer = WritingService(repo, model_provider, material_acquirer=acquire)
        self.acquire, self.sleep = acquire, sleep
        # Test transports replace only the provider selected by the saved commission.
        self.line_client = line_client
        self.exa_client = exa_client
        self.repo, self.project = repo, project

    @property
    def progress(self) -> Checkpoint:
        return self.state.data

    def _save(self, phase, status="running"):
        row = self.journal.transition(self.epoch, self.progress, phase, status)
        self.phase = row["phase"]
        if row["status"] == "pause_requested":
            raise ProductionPaused()
        return row

    def _research(self, run_id):
        state = research.advance_job(
            self.journal,
            self.config,
            self.progress,
            run_id,
            self.research_provider,
            on_reserve=lambda: self._save(self.phase),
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
        return state["state"] == "completed"

    def _materials(self):
        research_id = initial_research_id(self.config)
        config = CompleteResearchPreparation(
            operation_id=uuid5(self.config.run_id, "materials/1"),
            research_run_id=research_id,
            acquisition=self.config.settings.acquisition,
            assignment=assignment(self.config, progress=self.progress),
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

    def _terminal_materials(self):
        index = self.progress["material_question_index"]
        questions = self.progress["material_questions"]
        if index == len(questions):
            # Building the next command may have failed after the last answer.
            return True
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
            if not self._research(UUID(result["child_run_id"])):
                return False
            result = research.resolve_terminal(
                self.journal,
                self.writer,
                self.progress,
                question,
                guard=lambda: self.journal.check_dispatch(self.epoch),
            )
        self.state.record_answer(result, bound=bound)
        if result.get("status") != "resolved":
            raise ContractError("episode_terminal_research_unresolved")
        if self.progress["material_question_index"] == len(questions):
            self.state.finish_materials()
        return True

    def _produce(self, *, wait, poll_seconds, recognition_retry):
        """Each completed phase commits once, including the next child identity."""
        validated = None
        while True:
            phase = self.phase
            match phase:
                case "research":
                    ready = self._research(initial_research_id(self.config))
                    following = "materials"
                case "materials":
                    self._materials()
                    ready, following = True, "writing"
                case "writing":
                    following, validated = writing.advance(self.writer, self.state, self.project)
                    if validated and (gap := validated.outcome.get("shortfall")):
                        self.progress.update(
                            shortfall=gap,
                            short_script_hash=validated.outcome["script_hash"],
                            error_code=short_script.PENDING,
                        )
                        return self._save(following, "needs_attention")
                    ready = True
                case "research_handoff":
                    ready = self._research(UUID(self.progress["pending_research_run_id"]))
                    following = "writing"
                case "terminal_materials":
                    ready = self._terminal_materials()
                    following = "writing" if self.state.current is None else phase
                case "audio":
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
                case _:
                    raise ContractError("episode_unknown_phase")
            if not ready:
                row = self._save(phase, "waiting")
                if not wait:
                    return row
                self.sleep(poll_seconds)
                self.journal.check_dispatch(self.epoch)
                continue
            if following == "writing" and self.state.current is None:
                journal = WritingJournal(self.repo, self.project)
                self.state.register(writing.command(self.config, journal, self.progress))
            # A failed write must report the phase matching the already advanced progress.
            self.phase = following
            self._save(self.phase)

    def run(
        self,
        *,
        wait=True,
        poll_seconds=15,
        resume_revision=None,
        accept_short_script=False,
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
            row = self.journal.claim(resume_revision=resume_revision, accept_short_script=accept_short_script)
            if row["status"] in ("assembled", "accepted"):
                return row
            self.config = ProductionConfig.model_validate(row["configuration"])
            self.epoch, self.phase = row["epoch"], row["phase"]
            self.state = EpisodeProgress(row["progress"])
            self.progress.pop("error_code", None)
            self.progress.pop(budget_recovery.SUMMARY, None)
            with bind(self.journal, self.epoch):
                try:
                    if (
                        self.progress.get(episode_editorial_policy.KEY)
                        != episode_editorial_policy.POLICY_VERSION
                    ):
                        raise ContractError("unsupported_episode_editorial_policy")
                    return self._produce(
                        wait=wait, poll_seconds=poll_seconds, recognition_retry=recognition_retry
                    )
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
