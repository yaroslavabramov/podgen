"""One command boundary shared by HTTP and worker, with exact revision preconditions."""

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import budget_recovery, providers, review
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.service import EpisodeProduction
from podgen.runtime.evaluation.cost_budget import microusd
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE

PRODUCTION_COMMANDS = ("run", "resume", "continue_budget")


def validate_budget(journal, row, operation, payload):
    if operation not in PRODUCTION_COMMANDS:
        return
    stop = budget_recovery.describe(journal, row)
    if operation == "continue_budget":
        if stop is None or stop["stop_id"] != payload["budget_stop_id"]:
            raise Conflict("episode_writing_budget_stop_changed")
        if microusd(payload["max_total_usd"]) <= stop["limit_microusd"]:
            raise ContractError("run_cost_allowance_invalid")
    elif stop is not None:
        raise Conflict("episode_writing_budget_authorization_required")


def validate(row, operation, payload, *, paid):
    if row["revision"] != payload["expected_revision"]:
        raise Conflict("episode_changed_reload_before_action")
    if operation in (*PRODUCTION_COMMANDS, "repair") and not paid:
        raise ContractError("paid_actions_disabled_on_this_installation")
    if operation in PRODUCTION_COMMANDS and row["status"] in ("assembled", "accepted"):
        raise Conflict("episode_automatic_work_finished")
    if operation == "run" and row["desired_state"] == "paused":
        raise Conflict("episode_paused_use_resume")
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


def execute(repo, project, job, *, paid):
    from uuid import UUID

    journal = ProductionJournal(repo, project, job["run_id"])
    operation, payload = job["operation"], job["payload"]
    if operation in PRODUCTION_COMMANDS:
        # The production service owns its own lock, journals, dispatch guards and uncertain outcomes.
        row = journal.read()
        # A pause submitted after queueing vetoes dispatch. Complete the control
        # operation without treating the user's deliberate pause as a failure.
        if (
            row["status"] not in ("assembled", "accepted")
            and row["desired_state"] == "paused"
            and (operation == "run" or row["revision"] != payload["expected_revision"])
        ):
            return journal.transition(row["epoch"], row["progress"], row["phase"], "paused")
        validate(row, operation, payload, paid=paid)
        settings = ProductionConfig.model_validate(row["configuration"]).settings
        providers.credentials(repo, project, settings, row["progress"])
        if operation == "resume":
            journal.request("running")
        options = {}
        if operation == "continue_budget":
            options["budget_extension"] = budget_recovery.Extension(
                expected_revision=payload["expected_revision"],
                stop_id=payload["budget_stop_id"],
                max_total_usd=payload["max_total_usd"],
            )
        return EpisodeProduction(
            repo,
            project,
            job["run_id"],
            research_provider=providers.research_provider(settings),
            model_provider=providers.model_provider,
            audio_transport=providers.audio_transport(),
            recognition_transport=providers.recognition_transport(settings),
        ).run(**options)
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
        )
