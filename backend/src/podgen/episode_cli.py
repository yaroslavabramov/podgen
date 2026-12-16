"""Prepare and operate one durable episode from an ordinary topic."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from pydantic import ValidationError

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.episodes.production.contracts import (
    AudioVerification,
    ProductionConfig,
    ProductionSettings,
    ShowHosts,
)
from podgen.episodes.production.export import export, status
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.service import EpisodeProduction
from podgen.episodes.production.settings import from_references
from podgen.persistence.database import Database
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from podgen.persistence.text_projections import text_projections

DEFAULT_AUDIO_VERIFICATION = dict(
    price=dict(
        usd_per_audio_minute="0.006",
        source_url="https://docs.fish.audio/developer-guide/models-pricing/pricing-and-rate-limits",
        checked_at="2026-11-12",
    )
)


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--project", type=UUID)
    root.add_argument("--actor", type=UUID)
    root.add_argument("--objects", type=Path)
    root.add_argument("--reference-state", type=Path)
    root.add_argument("--env-file", type=Path)
    root.add_argument("--run-id", type=UUID, required=True)
    commands = root.add_subparsers(dest="operation", required=True)
    for name in (
        "prepare",
        "start",
        "run",
        "status",
        "pause",
        "resume",
        "export",
        "review",
        "repair",
        "accept",
        "retry-recognition",
        "continue-editorial",
    ):
        child = commands.add_parser(name)
        if name in ("prepare", "start"):
            child.add_argument("--topic", required=True)
            child.add_argument("--output-language", default="ru")
            child.add_argument("--min-seconds", type=int, default=720)
            child.add_argument("--target-seconds", type=int, default=810)
            child.add_argument("--max-seconds", type=int, default=900)
            child.add_argument("--settings", type=Path)
            child.add_argument("--reviewer-profile", type=Path, help="Use this model profile reference JSON")
            child.add_argument("--research-template", type=Path)
            child.add_argument("--audio-template", type=Path)
            child.add_argument("--max-research-jobs", type=int)
            child.add_argument("--audio-budget-usd")
            child.add_argument(
                "--hosts", type=Path, help="ShowHosts JSON; records the episode as a two-host conversation"
            )
        if name in ("start", "run", "resume"):
            child.add_argument("--step", action="store_true", help="Return when research needs another poll")
            child.add_argument("--poll-seconds", type=float, default=15)
            child.add_argument("--export-dir", type=Path, required=name == "start")
        if name in ("export", "review", "repair", "accept"):
            child.add_argument("--export-dir", type=Path, required=True)
        if name == "review":
            child.add_argument(
                "--reprocess-reason",
                help="Rebuild findings from the saved recognition under the current routing; no provider call",
            )
        if name == "repair":
            child.add_argument("--candidate-id", type=UUID, action="append", required=True)
            child.add_argument("--reason", default="The user confirmed these findings on the review page.")
        if name in ("accept", "retry-recognition"):
            child.add_argument("--reason", required=True)
        if name == "continue-editorial":
            child.add_argument("--expected-revision", type=int, required=True)
            child.add_argument("--reason", required=True)
            child.add_argument("--additional-input-tokens", type=int, required=True)
            child.add_argument("--additional-output-tokens", type=int, default=0)
            child.add_argument("--terminal-cut", action="store_true", help="Archived episode policy only.")
    return root


def repository(args):
    state = json.loads(args.reference_state.read_text()) if args.reference_state else {}
    project, actor = args.project or state.get("project"), args.actor or state.get("actor")
    objects = args.objects or state.get("objects")
    url = os.environ.get("PODGEN_DATABASE_URL") or state.get("database_url")
    if not all((project, actor, objects, url)):
        raise ContractError("episode_repository_configuration_required")
    database = Database(url)
    return Repository(database, FileObjectStore(Path(objects)), UUID(str(actor)), purpose="evaluation"), UUID(
        str(project)
    )


def configuration(args, repo, project):
    if args.settings:
        if any((args.research_template, args.audio_template, args.max_research_jobs, args.audio_budget_usd)):
            raise ContractError("episode_settings_inputs_are_mutually_exclusive")
        settings = ProductionSettings.model_validate_json(args.settings.read_bytes())
    else:
        if not all(
            (
                args.reference_state,
                args.research_template,
                args.audio_template,
                args.max_research_jobs is not None,
                args.audio_budget_usd is not None,
            )
        ):
            raise ContractError("episode_settings_or_explicit_reference_settings_required")
        settings = from_references(
            repo,
            project,
            args.reference_state,
            args.research_template,
            args.audio_template,
            max_research_jobs=args.max_research_jobs,
            audio_budget=args.audio_budget_usd,
        )
    if args.reviewer_profile is not None:
        settings = settings.model_copy(
            update=dict(
                reviewer_profile_ref=ArtifactRef.model_validate_json(args.reviewer_profile.read_bytes())
            )
        )
    if settings.audio_verification is None:
        # New episodes recognize their assembled master and repair added or omitted content.
        settings = settings.model_copy(
            update=dict(audio_verification=AudioVerification.model_validate(DEFAULT_AUDIO_VERIFICATION))
        )
    return ProductionConfig(
        run_id=args.run_id,
        topic=args.topic,
        output_language=args.output_language,
        min_seconds=args.min_seconds,
        target_seconds=args.target_seconds,
        max_seconds=args.max_seconds,
        settings=settings,
        **(
            dict(format="dialogue", hosts=ShowHosts.model_validate_json(args.hosts.read_text()))
            if args.hosts
            else {}
        ),
    )


def reviewing(args, repo, project, journal):
    from podgen.episodes.production import review

    if args.operation == "repair":
        settings = ProductionConfig.model_validate(journal.read()["configuration"]).settings
        review.repair(
            repo,
            project,
            journal,
            args.candidate_id,
            providers.audio_transport(),
            providers.recognition_transport(settings),
            args.reason,
        )
    if args.operation == "accept":
        review.accept(repo, project, journal, args.reason)
        return dict(
            status(journal.read()),
            package=review.export_package(repo, project, journal.read(), args.export_dir),
        )
    if getattr(args, "reprocess_reason", None):
        review.reprocess(repo, project, journal.read(), args.reprocess_reason)
    return dict(
        status(journal.read()), review=review.export_review(repo, project, journal.read(), args.export_dir)
    )


@text_projections()
def operate(args, repo, project):
    """Share verified source files across generation and its immediate export."""
    journal = ProductionJournal(repo, project, args.run_id)
    if args.operation in ("prepare", "start"):
        prepare(repo, project, configuration(args, repo, project))
    if args.operation == "pause":
        return status(journal.request("paused"))
    if args.operation == "export":
        return export(journal, args.export_dir)
    if args.operation in ("review", "repair", "accept"):
        return reviewing(args, repo, project, journal)
    if args.operation == "retry-recognition":
        from podgen.episodes.production.audio import retry_recognition

        outcome = retry_recognition(repo, project, journal.read(), args.reason)
        return dict(status(journal.read()), recognition_retry=outcome)
    if args.operation == "continue-editorial":
        from podgen.episodes.production.editorial_recovery import authorize

        return status(
            authorize(
                journal,
                expected_revision=args.expected_revision,
                reason=args.reason,
                additional_input=args.additional_input_tokens,
                additional_output=args.additional_output_tokens,
                terminal_cut=args.terminal_cut,
            )
        )
    row = journal.read()
    if args.operation in ("prepare", "status") or row["status"] in ("assembled", "accepted"):
        if getattr(args, "export_dir", None):
            return export(journal, args.export_dir)
        return status(row)
    if args.operation == "resume":
        row = journal.request("running")
    if args.operation == "run" and row["desired_state"] == "paused":
        return status(row)
    if args.poll_seconds <= 0:
        raise ContractError("episode_poll_interval_must_be_positive")
    settings = ProductionConfig.model_validate(row["configuration"]).settings
    providers.credentials(repo, project, settings, row["progress"])
    runner = EpisodeProduction(
        repo,
        project,
        args.run_id,
        research_provider=providers.research_provider(settings.research_profile),
        model_provider=providers.model_provider,
        audio_transport=providers.audio_transport(),
        recognition_transport=providers.recognition_transport(settings),
    )
    row = runner.run(wait=not args.step, poll_seconds=args.poll_seconds)
    return export(journal, args.export_dir) if args.export_dir else status(row)


def main(argv=None):
    args = parser().parse_args(argv)
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    repo = None
    try:
        repo, project = repository(args)
        result = operate(args, repo, project)
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result["state"] == "needs_attention" and args.operation != "continue-editorial" else 0
    except (ContractError, ValidationError) as error:
        print(json.dumps(dict(ok=False, code=getattr(error, "code", "validation_error")), ensure_ascii=False))
        return 2
    finally:
        if repo is not None:
            repo.database.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
