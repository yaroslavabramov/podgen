"""Frozen whole-episode writing and independent readings; model calls require run or resume."""

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import UUID

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.database import Database
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from podgen.persistence.text_projections import text_projections
from podgen.runtime.evaluation.contracts import RunFailure, RunLimits, WritingRunCommand
from podgen.runtime.evaluation.credit_recovery import recovery_hint
from podgen.runtime.evaluation.export import export_run
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile
from podgen.runtime.evaluation.service import WritingEvaluation
from podgen.runtime.models.contracts import ProviderFault
from podgen.runtime.models.openai_provider import OpenAIProvider


def wire_ref(value, model):
    data = json.loads(Path(value[1:]).read_text() if value.startswith("@") else value)
    return model.model_validate(data)


def parser(*, research=False):
    root = argparse.ArgumentParser(
        description="Frozen episode writing with independent listener and factual readings"
    )
    root.add_argument("--env-file", type=Path)
    root.add_argument("--project", type=UUID, required=True)
    root.add_argument("--actor", type=UUID, required=True)
    root.add_argument("--objects", type=Path, required=True)
    sub = root.add_subparsers(dest="command", required=True)
    profile = sub.add_parser("profile-create")
    profile.add_argument("--model", required=True)
    profile.add_argument("--provider", choices=["openai", "anthropic"], default="openai")
    profile.add_argument("--context-limit", type=int, required=True)
    profile.add_argument("--output-limit", type=int, default=65536)
    profile.add_argument(
        "--reasoning-effort", choices=["none", "low", "medium", "high", "xhigh"], default="high"
    )
    profile.add_argument("--verbosity", choices=["low", "medium", "high"], default="high")
    profile.add_argument("--timeout-seconds", type=int, default=1800)
    profile.add_argument("--background", action="store_true")
    profile.add_argument(
        "--store",
        action="store_true",
        help="Explicitly authorize standard provider response storage",
    )
    profile.add_argument(
        "--allow-reader-background",
        action="store_true",
        help="Allow temporary OpenAI storage for recoverable Terra script readings and rechecks",
    )
    profile.add_argument(
        "--roles",
        nargs="+",
        choices=["writer", "editorial_reviewer", "planner", "plan_reviewer"],
        default=["writer", "editorial_reviewer"],
    )
    profile.add_argument("--operation-id", type=UUID)
    profile.add_argument("--out", type=Path, required=True)
    accepted = sub.add_parser(
        "accepted-plan-export", help="Get the exact reviewed plan reference for a subsequent fixed-plan run"
    )
    accepted.add_argument("--run-id", type=UUID, required=True)
    accepted.add_argument("--out", type=Path, required=True)
    script = sub.add_parser("script-import")
    script.add_argument("--file", type=Path, required=True, help="Pure full WriteOutput JSON")
    script.add_argument("--out", type=Path, required=True)
    run = sub.add_parser("run")
    run.add_argument("--run-id", type=UUID, required=True)
    run.add_argument("--case", required=True)
    from podgen.writing.behavior import NAMES

    if research:
        run.add_argument("--behavior-profile", choices=NAMES, default="existing/1")
        run.add_argument("--editorial-pass", type=int, choices=(1, 2, 3), default=1)
    run.add_argument("--fixed-plan-input-ref")

    run.add_argument(
        "--author-ref",
        required=True,
        help="Exact author RuntimeRef JSON or @file; never the complete staging report",
    )
    run.add_argument("--writer-profile", required=True)
    run.add_argument("--reviewer-profile", required=True)
    run.add_argument(
        "--plan-mode", choices=["fixed-plan", "own-plan"], default="fixed-plan" if research else "own-plan"
    )
    run.add_argument("--planner-profile")
    run.add_argument("--plan-reviewer-profile")
    run.add_argument("--max-plan-revisions", type=int, choices=[0, 1], default=1)
    if research:
        run.add_argument(
            "--review-mode",
            choices=["informed-v1", "independent-readings/1"],
            default="independent-readings/1",
        )
    else:
        run.set_defaults(review_mode="independent-readings/1")
    run.add_argument("--max-script-revisions", type=int, choices=[0, 1, 2], default=2)
    run.add_argument("--initial-script-ref", help="Saved complete script RuntimeRef JSON or @file")
    run.add_argument("--repeat-index", type=int, default=0)
    from podgen.runtime.evaluation.wire_budget import PRODUCTION_RUN_LIMITS

    run.add_argument(
        "--max-total-input-tokens",
        type=int,
        default=196608 if research else PRODUCTION_RUN_LIMITS["max_total_input_tokens"],
    )
    run.add_argument(
        "--max-total-output-tokens",
        type=int,
        default=131072 if research else PRODUCTION_RUN_LIMITS["max_total_output_tokens"],
    )
    run.add_argument(
        "--max-elapsed-seconds",
        type=int,
        default=7200 if research else PRODUCTION_RUN_LIMITS["max_elapsed_seconds"],
    )
    run.add_argument(
        "--review-anchor-policy",
        choices=["strict", "bounded-selection-v1"],
        default="strict" if research else "bounded-selection-v1",
    )
    run.add_argument("--export-dir", type=Path, required=True)
    from podgen.runtime.evaluation.source_result_recovery_cli import add_command as add_source_recovery

    add_source_recovery(sub)
    for command in ["resume", "inspect"]:
        command_parser = sub.add_parser(command)
        command_parser.add_argument("--run-id", type=UUID, required=True)
        command_parser.add_argument("--export-dir", type=Path, required=True)
        if command == "resume":
            command_parser.add_argument(
                "--max-elapsed-seconds",
                type=int,
                help="Explicit absolute elapsed ceiling for this saved run; token and revision limits remain unchanged",
            )
            command_parser.add_argument("--repair-review-anchors", action="store_true")
            action = command_parser.add_mutually_exclusive_group()
            action.add_argument("--retry-credit-refusal", type=UUID, metavar="INVOCATION_UUID")
            action.add_argument("--repair-plan-targets", type=UUID, metavar="INVOCATION_UUID")
            action.add_argument("--retry-input-budget", type=UUID, metavar="INVOCATION_UUID")
            action.add_argument("--retry-total-input-budget", type=UUID, metavar="INVOCATION_UUID")
            action.add_argument(
                "--readmit-reading",
                type=UUID,
                metavar="INVOCATION_UUID",
                help="Admit a rejected saved reading again under its successor admission contract; no model call",
            )
            command_parser.add_argument(
                "--max-total-usd",
                help="Explicit USD limit for a run-cost-budget/1 run after its proven unsent cost refusal",
            )
            command_parser.add_argument(
                "--max-total-input-tokens",
                type=int,
                help="Explicit run-wide input ceiling after a proven unsent total-input refusal",
            )
            command_parser.add_argument(
                "--max-input-tokens",
                type=int,
                help="Local token allowance for the exact unsent request; context and total run limits still apply",
            )
            command_parser.add_argument(
                "--max-visible-bytes",
                type=int,
                help="Local byte allowance for the exact unsent request; token/context/run limits still apply",
            )
    from podgen.editorial_cli import add_commands
    from podgen.runtime.evaluation.planning_continuation.cli import add_command

    add_commands(sub, research=research)
    continuation = add_command(sub)
    from podgen.runtime.evaluation.editorial_continuation.cli import add_command as add_editorial_continuation

    add_editorial_continuation(sub)
    for action in (run, sub.choices["resume"], continuation):
        action.add_argument(
            "--stop-after-plan",
            action="store_true",
            help="Return the approved own plan before writing. Resume this run ID to write the episode.",
        )
    return root


@text_projections()
def main(argv=None, *, research=False):
    args = parser(research=research).parse_args(argv)
    if args.env_file:
        from dotenv import load_dotenv

        load_dotenv(args.env_file, override=False)
    if not os.environ.get("PODGEN_DATABASE_URL"):
        print(json.dumps({"ok": False, "code": "missing_database_url"}), file=sys.stderr)
        return 2
    repo = Repository(
        Database(os.environ["PODGEN_DATABASE_URL"]),
        FileObjectStore(args.objects),
        args.actor,
        purpose="evaluation",
    )
    try:
        if args.command == "recover-source-result":
            from podgen.runtime.evaluation.source_result_recovery_cli import execute

            print(json.dumps(execute(args, repo), ensure_ascii=False))
            return 0
        if args.command in (
            "research-materials-prepare",
            "editorial-source-import",
            "editorial-import",
            "fixed-editorial-import",
            "preview",
        ):
            from podgen.editorial_cli import execute

            print(json.dumps(execute(args, repo, wire_ref), ensure_ascii=False))
            return 0
        if args.command == "accepted-plan-export":
            from podgen.runtime.evaluation.reusable_plan import export_plan_ref

            result = export_plan_ref(EvaluationJournal(repo, args.project), args.run_id).model_dump(
                mode="json"
            )
            args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(result))
            return 0
        if args.command == "script-import":
            from podgen.runtime.evaluation.script_import import import_script

            ref = import_script(repo, args.project, args.file.read_bytes())
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(ref.model_dump(mode="json"), indent=2) + "\n")
            print(json.dumps(dict(script_ref=ref.model_dump(mode="json")), ensure_ascii=False))
            return 0
        if args.command == "profile-create":
            profile = create_profile(
                repo,
                args.project,
                model=args.model,
                provider=args.provider,
                context_limit=args.context_limit,
                output_limit=args.output_limit,
                reasoning_effort=args.reasoning_effort,
                verbosity=args.verbosity,
                timeout_seconds=args.timeout_seconds,
                background=args.background,
                store=args.store,
                allow_reader_background=args.allow_reader_background,
                operation_id=args.operation_id,
                roles=args.roles,
            )
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(profile.ref.model_dump(mode="json"), indent=2) + "\n")
            print(
                json.dumps(
                    dict(
                        profile_ref=profile.ref.model_dump(mode="json"),
                        configuration=profile.payload,
                        qualified=False,
                    ),
                    ensure_ascii=False,
                )
            )
            return 0
        if args.command == "inspect":
            print(
                json.dumps(export_run(repo, args.project, args.run_id, args.export_dir), ensure_ascii=False)
            )
            return 0
        journal = EvaluationJournal(repo, args.project)
        if args.command == "resume":
            data = journal.manifest(args.run_id)["command"]
            command = WritingRunCommand.model_validate(
                {"input_contract": "legacy-author-materials/1", "review_mode": "informed-v1", **data}
            )
        elif args.command == "continue-editorial":
            from podgen.runtime.evaluation.editorial_continuation.cli import command_for, prepare

            command = command_for(args, journal)
            if args.preview_only:
                print(json.dumps(prepare(repo, command, args.export_dir), ensure_ascii=False))
                return 0
        elif args.command == "continue-planning":
            from podgen.runtime.evaluation.planning_continuation.cli import command_for, prepare

            if args.preview_only and args.stop_after_plan:
                raise ContractError("choose_preview_or_stop_after_plan")
            command = command_for(args, journal)
            if args.preview_only:
                print(json.dumps(prepare(repo, command, args.export_dir), ensure_ascii=False))
                return 0
        else:
            command = WritingRunCommand(
                run_id=args.run_id,
                project_id=args.project,
                actor_id=args.actor,
                case_id=args.case,
                behavior_profile=getattr(args, "behavior_profile", "production/1"),
                editorial_pass=getattr(args, "editorial_pass", 1),
                fixed_plan_input_ref=wire_ref(args.fixed_plan_input_ref, RuntimeRef)
                if args.fixed_plan_input_ref
                else None,
                author_ref=wire_ref(args.author_ref, RuntimeRef),
                writer_profile_ref=wire_ref(args.writer_profile, ArtifactRef),
                reviewer_profile_ref=wire_ref(args.reviewer_profile, ArtifactRef),
                plan_mode=args.plan_mode,
                planner_profile_ref=wire_ref(args.planner_profile, ArtifactRef)
                if args.planner_profile
                else None,
                plan_reviewer_profile_ref=wire_ref(args.plan_reviewer_profile, ArtifactRef)
                if args.plan_reviewer_profile
                else None,
                max_plan_revisions=args.max_plan_revisions,
                review_mode=args.review_mode,
                max_script_revisions=args.max_script_revisions,
                initial_script_ref=wire_ref(args.initial_script_ref, RuntimeRef)
                if args.initial_script_ref
                else None,
                repeat_index=args.repeat_index,
                review_anchor_policy=args.review_anchor_policy,
                limits=RunLimits(
                    max_total_input_tokens=args.max_total_input_tokens,
                    max_total_output_tokens=args.max_total_output_tokens,
                    max_elapsed_seconds=args.max_elapsed_seconds,
                ),
            )

        def provider(profile):
            if profile.provider == "anthropic":
                from podgen.runtime.models.anthropic_provider import AnthropicProvider
                from podgen.runtime.models.messages_versions import api_version

                return AnthropicProvider(
                    os.environ.get("ANTHROPIC_API_KEY", ""),
                    api_version=api_version(profile.adapter_version),
                    timeout_seconds=profile.timeout_policy.get("rpc_timeout_seconds", 1800),
                )
            return OpenAIProvider(
                os.environ.get("OPENAI_API_KEY", ""),
                timeout_seconds=profile.timeout_policy.get("rpc_timeout_seconds", 1800),
            )

        print(
            json.dumps(
                dict(event="run_started", run_id=str(command.run_id), case_id=command.case_id),
                ensure_ascii=False,
            ),
            flush=True,
        )
        try:
            result = WritingEvaluation(repo, provider).run(
                command,
                stop_after_plan=args.stop_after_plan,
                repair_review_anchors=getattr(args, "repair_review_anchors", False),
                retry_credit_refusal=getattr(args, "retry_credit_refusal", None),
                repair_plan_targets=getattr(args, "repair_plan_targets", None),
                retry_input_budget=getattr(args, "retry_input_budget", None),
                max_visible_bytes=getattr(args, "max_visible_bytes", None),
                max_input_tokens=getattr(args, "max_input_tokens", None),
                retry_total_input_budget=getattr(args, "retry_total_input_budget", None),
                readmit_reading=getattr(args, "readmit_reading", None),
                max_total_input_tokens=getattr(args, "max_total_input_tokens", None)
                if args.command == "resume"
                else None,
                max_total_usd=getattr(args, "max_total_usd", None) if args.command == "resume" else None,
                max_elapsed_seconds=getattr(args, "max_elapsed_seconds", None)
                if args.command == "resume"
                else None,
            )
        finally:
            if journal.run(command.run_id):
                export_run(repo, args.project, command.run_id, args.export_dir)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] != "needs_attention" else 2
    except (ContractError, RunFailure, ProviderFault, ValueError) as error:
        code = getattr(error, "code", "invalid_cli_configuration")
        print(
            json.dumps(
                dict(
                    ok=False,
                    code=code,
                    run_id=str(args.run_id) if hasattr(args, "run_id") else None,
                    invocation_id=str(error.invocation_id) if getattr(error, "invocation_id", None) else None,
                    message=recovery_hint(code),
                ),
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
