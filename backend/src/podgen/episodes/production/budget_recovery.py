"""Recover only the current, proven unsent writing-budget refusal of an episode."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain import cost_budget
from podgen.domain.errors import Conflict
from podgen.runtime.evaluation.contracts import WritingRunCommand
from podgen.runtime.evaluation.episode_editorial_policy import KEY as EPISODE_POLICY
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.total_input_recovery import (
    COST_FAILURE,
    attempt_snapshot,
    authorize_total_input_retry,
    effective_cost_limit,
)
from podgen.runtime.evaluation.turn_evidence import evidence_target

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


def _retry_cost(journal, target, budget, spent_before, spent):
    # Tool-assisted roles may have completed earlier turns. Only the last
    # physical request, with its own exact input count, will be sent on retry.
    physical = evidence_target(journal, target)
    refused = physical[1] if physical else target
    body = journal.request(refused)
    reserve = cost_budget.request_reservation(
        budget, body, refused["input_tokens"], body["max_output_tokens"]
    )
    stage = body["metadata"].get("podgen_stage", target["stage"])
    return dict(
        minimum_total_microusd=spent_before + cost_budget.minimum_limit(budget, stage, spent + reserve),
        reservation_microusd=reserve,
    )


def summary(episode, row, *, include_retry_cost=True):
    run_id = _writing_run(row)
    if run_id is None:
        return None
    journal = EvaluationJournal(episode.repo, episode.project)
    with journal.read_operation():
        head = _refused_head(journal, run_id)
        if head is None:
            return None
        entry = str(head["last_entry_id"])
        existing = row["progress"].get(SUMMARY)
        if (
            existing is not None
            and existing["entry_id"] == entry
            and (not include_retry_cost or "retry_cost" in existing)
        ):
            return existing
        refusal = _refusal(journal, run_id, head)
        if refusal is None:
            return None
        manifest, attempts, target = refusal
        budget = cost_budget.active(manifest)
        limit = effective_cost_limit(journal, run_id, manifest=manifest, attempts=attempts)
        spent_before = budget["spent_before_microusd"] if EPISODE_POLICY in manifest["command"] else 0
        spent = head["accounting"].get(cost_budget.FIELD, 0)
        snapshot = dict(
            entry_id=entry,
            details=dict(
                stage=target["stage"],
                recorded_microusd=spent_before + spent,
                limit_microusd=spent_before + limit,
                stage_limit_microusd=spent_before + cost_budget.stage_ceiling(budget, target["stage"], limit),
            ),
        )
        if include_retry_cost:
            snapshot["retry_cost"] = _retry_cost(journal, target, budget, spent_before, spent)
        return snapshot


def describe(episode, row, *, include_retry_cost=False):
    """Expose only pricing and stage metadata from the stopped writing run."""
    snapshot = summary(episode, row, include_retry_cost=include_retry_cost)
    if snapshot is None:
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

    journal = EvaluationJournal(episode.repo, episode.project)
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
