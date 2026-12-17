"""Recover only the current, proven unsent writing-budget refusal of an episode."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain import cost_budget
from podgen.domain.errors import Conflict
from podgen.runtime.editorial.contracts import WritingRunCommand
from podgen.runtime.editorial.episode_editorial_policy import KEY as EPISODE_POLICY
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.retry import failed_request
from podgen.runtime.editorial.total_input_recovery import (
    COST_FAILURE,
    attempt_snapshot,
    authorize_total_input_retry,
    effective_cost_limit,
)

SUMMARY = "writing_budget_stop"


@dataclass(frozen=True)
class Extension:
    expected_revision: int
    stop_id: str
    max_total_usd: str


def may_be_stopped(phase, error_code):
    return phase == "writing" and error_code == COST_FAILURE


def _writing_run(row):
    progress = row["progress"]
    if may_be_stopped(row["phase"], progress.get("error_code")):
        if run_id := progress.get("writing_run_id"):
            return UUID(run_id)
    return None


def _refused_head(journal, run_id):
    current = journal.execution.current_head(run_id)
    if not current or current["phase"] != "validation_failed":
        # A grant switches the writing head to its prepared retry. If a worker
        # stopped right after granting it, conventional resume can adopt it.
        return None
    if journal.run(run_id)["failure_code"] != COST_FAILURE:
        return None
    return current


def _refusal(journal, run_id, head):
    manifest = journal.manifest(run_id)
    attempts = attempt_snapshot(journal, run_id, manifest=manifest)
    target = attempts[-1] if attempts else None
    if (
        not target
        or target["status"] != "validation_failed"
        or target["invocation_id"] != head["active_attempt_id"]
    ):
        return None
    return manifest, attempts, target


def summary(episode, row):
    """Capture the stop once when the worker saves the failed episode."""
    run_id = _writing_run(row)
    if run_id is None:
        return None
    journal = WritingJournal(episode.repo, episode.project)
    with journal.read_operation():
        head = _refused_head(journal, run_id)
        if head is None:
            return None
        entry = str(head["last_entry_id"])
        refusal = _refusal(journal, run_id, head)
        if refusal is None:
            return None
        manifest, attempts, target = refusal
        budget = cost_budget.active(manifest)
        limit = effective_cost_limit(journal, run_id, manifest=manifest, attempts=attempts)
        spent_before = budget["spent_before_microusd"] if EPISODE_POLICY in manifest["command"] else 0
        spent = head["accounting"].get(cost_budget.FIELD, 0)
        required = failed_request(journal, target)["required_microusd"]
        minimum = cost_budget.minimum_limit(budget, target["stage"], spent + required)
        return dict(
            entry_id=entry,
            details=dict(
                stage=target["stage"],
                recorded_microusd=spent_before + spent,
                limit_microusd=spent_before + limit,
                stage_limit_microusd=spent_before + cost_budget.stage_ceiling(budget, target["stage"], limit),
            ),
            retry_cost=dict(minimum_total_microusd=spent_before + minimum),
        )


def describe(row, *, include_retry_cost=False):
    snapshot = row["progress"].get(SUMMARY)
    if snapshot is None or not may_be_stopped(row["phase"], row["progress"].get("error_code")):
        return None
    details = dict(snapshot["details"], stop_id=snapshot["entry_id"])
    if include_retry_cost:
        details["retry_cost"] = snapshot["retry_cost"]
    return details


def authorize(episode, row, extension: Extension):
    """The episode lease precedes the writing lease. Native admission archives the exact request."""
    run_id = _writing_run(row)
    if run_id is None:
        raise Conflict("episode_writing_budget_stop_changed")

    def guard():
        if episode.read()["revision"] != extension.expected_revision:
            raise Conflict("episode_changed_reload_before_action")

    journal = WritingJournal(episode.repo, episode.project)
    with journal.lock(run_id):
        with journal.read_operation():
            head = _refused_head(journal, run_id)
            if head is None or str(head["last_entry_id"]) != extension.stop_id:
                raise Conflict("episode_writing_budget_stop_changed")
            manifest = journal.manifest(run_id)
        command = WritingRunCommand.model_validate(manifest["command"])
        authorize_total_input_retry(
            journal,
            command,
            head["active_attempt_id"],
            None,
            guard=guard,
            max_total_usd=extension.max_total_usd,
        )
