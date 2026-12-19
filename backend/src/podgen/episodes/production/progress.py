"""One mutable episode checkpoint per runner lease. The journal owns atomic publication."""

from copy import deepcopy
from typing import TypedDict
from uuid import UUID

import podgen.runtime.editorial.workflow as episode_editorial_policy
from podgen.audio.assembly import pauses
from podgen.audio.synthesis import speech
from podgen.domain import cost_budget
from podgen.domain.errors import Conflict, ContractError
from podgen.research.exa.contents import VERSION as CONTENTS
from podgen.runtime.editorial.contracts import WritingRunCommand, command_payload
from podgen.writing import plan_editing

from . import dossier, duration_reference, speech_parts
from .contracts import ProductionConfig


class Checkpoint(TypedDict, total=False):
    """Persisted fields accumulate as production advances."""

    initial_research_brief: str
    studio_duration: dict
    source_loader: str
    speech_projection: str
    audio_partition: str
    audio_join_policy: str
    plan_editorial_policy: str
    episode_editorial_policy: str
    initial_writing_cost_usd: str
    research_jobs: list[str]
    research_status: dict
    materials_ref: dict
    writing_runs: list[str]
    writing_commands: dict[str, dict]
    writing_run_id: str
    writing_results: dict[str, dict]
    revisions_by_run: dict[str, int]
    revisions_used: int
    pending_research_run_id: str
    material_questions: list[dict]
    material_question_index: int
    material_question_results: dict[str, dict[str, dict]]
    continuation_script_ref: dict | None
    outcome_ref: dict
    shortfall: dict
    short_script_hash: str
    accepted_short_script: dict
    assembly_ref: dict
    audio_verification: dict
    audio_master: dict
    audio_repairs: dict
    audio_acceptance: dict
    error_code: str
    writing_budget_stop: dict


def initial_checkpoint(config: ProductionConfig) -> Checkpoint:
    """Pin current policies only for a newly inserted episode."""
    checkpoint: Checkpoint = {
        dossier.KEY: dossier.select(config.settings.research_instructions),
        "source_loader": CONTENTS,
        **speech.pin(config.hosts),
        speech_parts.KEY: speech_parts.VERSION,
        "audio_join_policy": pauses.VERSION,
        plan_editing.KEY: plan_editing.DIRECT,
        episode_editorial_policy.KEY: episode_editorial_policy.POLICY_VERSION,
        episode_editorial_policy.INITIAL_COST_KEY: (
            config.settings.writing_max_cost_usd or cost_budget.LIMIT_USD
        ),
    }
    if reading := duration_reference.studio_reading(config):
        checkpoint["studio_duration"] = reading.model_dump(mode="json")
    return checkpoint


class EpisodeProgress:
    def __init__(self, saved: Checkpoint):
        self.data = deepcopy(saved)

    @property
    def current(self) -> str | None:
        return self.data.get("writing_run_id")

    def register(self, command: WritingRunCommand) -> str:
        """Bind one immutable command before dispatch. A replay cannot rewind the active run."""
        identity = str(command.run_id)
        payload = command_payload(command)
        runs = self.data.get("writing_runs", [])
        commands = self.data.get("writing_commands", {})
        if identity in runs or identity in commands:
            if (
                self.current == identity
                and runs
                and runs[-1] == identity
                and commands.get(identity) == payload
            ):
                return identity
            raise Conflict("episode_writing_command_conflict")
        self.data.update(
            writing_runs=[*runs, identity],
            writing_commands={**commands, identity: payload},
            writing_run_id=identity,
        )
        return identity

    def pending_command(self) -> WritingRunCommand:
        """Restore the registered input. The writing run checks its saved fingerprint."""
        identity = self.current
        if not identity:
            raise ContractError("episode_writing_command_mismatch")
        payload = self.data.get("writing_commands", {}).get(identity)
        if not isinstance(payload, dict) or payload.get("run_id") != identity:
            raise ContractError("episode_writing_command_mismatch")
        return WritingRunCommand.model_validate(payload)

    def complete(self, run_id: UUID, result: dict, revisions: int) -> int:
        identity = str(run_id)
        if identity != self.current:
            raise Conflict("episode_writing_run_changed")
        self.data.setdefault("writing_results", {})[identity] = result
        counts = self.data.setdefault("revisions_by_run", {})
        counts[identity] = revisions
        self.data["revisions_used"] = sum(counts.values())
        return self.data["revisions_used"]

    def request_materials(self, questions: list[dict], script: dict | None):
        self.data.update(
            material_questions=questions, material_question_index=0, continuation_script_ref=script
        )

    def record_answer(self, result: dict, *, bound: bool):
        index = self.data["material_question_index"]
        if bound:
            answers = self.data.setdefault("material_question_results", {})
            answers.setdefault(self.data["writing_run_id"], {})[str(index)] = result
        if result.get("status") == "resolved":
            self.data["material_question_index"] = (
                index + 1 if bound else len(self.data["material_questions"])
            )

    def finish_materials(self):
        if self.data["material_question_index"] != len(self.data["material_questions"]):
            raise ContractError("episode_terminal_research_unresolved")
        # The next author command derives its parent from the retained history.
        self.data.pop("writing_run_id")
