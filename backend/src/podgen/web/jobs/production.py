"""Execute an episode command in a worker with a live production lease."""

from uuid import UUID

from podgen.domain.errors import Conflict
from podgen.episodes.production import budget_recovery, providers, recognition, review
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare_research_child
from podgen.episodes.production.service import EpisodeProduction

from ..commands import PRODUCTION_COMMANDS, validate


def execute(repo, project, job, *, paid, delivery_guard):
    journal = ProductionJournal(repo, project, job["run_id"], delivery_guard=delivery_guard)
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
        if operation == "resume" and not delayed and payload.get("accept_short_script"):
            options["accept_short_script"] = True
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
            delivery_guard=delivery_guard,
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
