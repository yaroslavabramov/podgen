"""One command boundary shared by HTTP and worker, with exact revision preconditions."""

from podgen.domain.cost_budget import microusd
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import budget_recovery, providers, recognition, review
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare_research_child
from podgen.episodes.production.service import EpisodeProduction
from podgen.persistence.database import one
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE

from .command_admission import lock_run
from .identity import audit
from .jobs import COMMANDS, transitions

PRODUCTION_COMMANDS = ("run", "resume", "continue_budget")


def validate_budget(stop, operation, payload):
    if operation == "continue_budget":
        if stop is None or stop["stop_id"] != payload["budget_stop_id"]:
            raise Conflict("episode_writing_budget_stop_changed")
        if microusd(payload["max_total_usd"]) <= stop["limit_microusd"]:
            raise ContractError("run_cost_allowance_invalid")
    elif stop is not None:
        raise Conflict("episode_writing_budget_authorization_required")


def validate(row, operation, payload, *, paid, hosted=False):
    if row["revision"] != payload["expected_revision"]:
        raise Conflict("episode_changed_reload_before_action")
    if operation in (*PRODUCTION_COMMANDS, "repair") and not paid:
        raise ContractError("paid_actions_disabled_on_this_installation")
    if operation in PRODUCTION_COMMANDS and row["status"] in ("assembled", "accepted"):
        raise Conflict("episode_automatic_work_finished")
    if operation == "run" and row["desired_state"] == "paused":
        raise Conflict("episode_paused_use_resume")
    if hosted and operation in PRODUCTION_COMMANDS:
        error = row["progress"].get("error_code")
        refused = row["phase"] == "audio" and error == recognition.REJECTED
        if payload.get("retry_recognition"):
            if operation != "resume" or not refused:
                raise Conflict("episode_recognition_retry_unavailable")
        elif refused:
            raise Conflict("episode_recognition_retry_required")
        elif row["phase"] == "audio" and error in recognition.TERMINAL:
            raise Conflict("episode_recognition_retry_unavailable")
    if operation == "continue_budget":
        if row["phase"] != "writing" or row["progress"].get("error_code") != COST_FAILURE:
            raise Conflict("episode_writing_budget_stop_changed")
        if not payload.get("max_total_usd") or not payload.get("budget_stop_id"):
            raise ContractError("episode_new_writing_budget_required")
    elif payload.get("max_total_usd") is not None or payload.get("budget_stop_id") is not None:
        raise ContractError("writing_budget_only_valid_for_budget_continuation")
    if operation in ("repair", "accept") and row["status"] != "assembled":
        raise Conflict("episode_requires_unaccepted_assembled_master")
    if operation in ("repair", "accept") and (
        (row["progress"].get("audio_verification") or {}).get("contract") != "episode-audio-verification/3"
    ):
        raise ContractError("episode_review_requires_verified_master")
    candidates = payload.get("candidate_ids", [])
    if operation == "repair" and (not candidates or len(set(candidates)) != len(candidates)):
        raise ContractError("repair_requires_unique_findings")
    if operation != "repair" and candidates:
        raise ContractError("findings_only_valid_for_repair")


def pause(store, run_id, *, expected_command_id=None):
    """Cancel a pending command or stop at the next safe boundary, atomically."""
    journal = ProductionJournal(store.repo, store.project, run_id)
    with store.repo.database.transaction() as tx:
        store.authorize(tx, write=True)
        lock_run(tx, store.project, run_id)
        row = one(
            tx,
            """SELECT * FROM web_commands WHERE project_id=:p AND actor_id=:a AND run_id=:r
                ORDER BY created_at DESC,command_id DESC LIMIT 1 FOR UPDATE""",
            p=store.project,
            a=store.repo.actor_id,
            r=run_id,
        )
        if store.hosted and (row["command_id"] if row else None) != expected_command_id:
            raise Conflict("episode_command_changed")
        if row and row["status"] not in ("queued", "running"):
            row = None
        if row and row["operation"] not in PRODUCTION_COMMANDS:
            raise Conflict("episode_not_pausable")
        if row and row["status"] == "queued":
            transitions.finish(tx, COMMANDS.job(row), store.funding, "cancelled")
        current = journal.request(
            "paused",
            tx=tx,
            settled=not row or row["status"] == "queued",
            cancel_revision=row["payload"]["expected_revision"]
            if row and row["status"] == "running"
            else None,
        )
        audit.record(tx, store, "pause", run_id, revision=current["revision"])
        return current


def execute(repo, project, job, *, paid, lease_guard):
    from uuid import UUID

    journal = ProductionJournal(repo, project, job["run_id"], lease_guard=lease_guard)
    operation, payload = job["operation"], job["payload"]
    if operation in PRODUCTION_COMMANDS:
        row = journal.read()
        delayed = job["resume_revision"] is not None
        revision = job["resume_revision"] if delayed else payload["expected_revision"]
        if row["desired_state"] == "paused" and (operation == "run" or row["revision"] != revision):
            return row
        if delayed:
            if row["status"] != "waiting" or row["revision"] != revision:
                raise Conflict("episode_changed_reload_before_action")
        else:
            validate(row, operation, payload, paid=paid, hosted=job.get("initiator_id") is not None)
        settings = ProductionConfig.model_validate(row["configuration"]).settings
        providers.credentials(repo, project, settings, row["progress"])
        if row["phase"] == "research" and not delayed and not row["progress"].get("research_status"):
            prepare_research_child(journal, row)
        options = dict(wait=False, resume_revision=revision)
        if operation == "resume" and not delayed and payload.get("retry_recognition"):
            options["recognition_retry"] = recognition.Retry(payload["reason"])
        if operation == "continue_budget" and not delayed:
            options["budget_extension"] = budget_recovery.Extension(
                expected_revision=revision,
                stop_id=payload["budget_stop_id"],
                max_total_usd=payload["max_total_usd"],
            )
        production = EpisodeProduction(
            repo,
            project,
            job["run_id"],
            lease_guard=lease_guard,
            research_provider=providers.research_provider(settings.research_profile),
            model_provider=providers.model_provider,
            audio_transport=providers.audio_transport(),
            recognition_transport=providers.recognition_transport(settings),
        )
        try:
            return production.run(**options)
        except Conflict as error:
            if error.code == "episode_changed_reload_before_action":
                # Pause can win during profile checks or research preparation,
                # after the first read but before the native coordinator claim.
                current = journal.read()
                if current["desired_state"] == "paused":
                    return current
            raise
    with journal.lock():
        row = journal.read()
        validate(row, operation, payload, paid=paid)
        if operation == "accept":
            return review.accept(repo, project, journal, payload["reason"])
        settings = ProductionConfig.model_validate(row["configuration"]).settings
        return review.repair(
            repo,
            project,
            journal,
            [UUID(c) for c in payload["candidate_ids"]],
            providers.audio_transport(),
            providers.recognition_transport(settings),
            payload["reason"],
            delivery=payload.get("repair_delivery"),
        )
