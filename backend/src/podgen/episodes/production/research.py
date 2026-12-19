"""Reuse prepared hosted jobs and the existing run-scoped material resolver."""

import json
from uuid import UUID, uuid5

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.research.hosted.commission import LineResearchRequired, MissingManifest
from podgen.research.hosted.contracts import Approval
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import advance
from podgen.research.instructions import text as research_text


def reserve_job(config, progress, run_id):
    """One slot per distinct hosted job, including the initial report. Polling reuses its slot."""
    identity = str(run_id)
    jobs = progress.setdefault("research_jobs", [])
    if identity in jobs:
        return False
    if len(jobs) >= config.settings.max_research_jobs:
        raise ContractError("episode_research_job_allowance_exhausted")
    jobs.append(identity)
    return True


def advance_job(parent, config, progress, run_id, provider, *, line=None, exa_factory=None, on_reserve=None):
    if reserve_job(config, progress, run_id) and on_reserve is not None:
        on_reserve()
    identity = str(run_id)
    child = ResearchJournal(parent.repo, parent.project, UUID(identity))

    def episode_approval(request_hash):
        return Approval(
            request_hash=request_hash,
            reason=f"Episode {config.run_id}: bounded research allowance in its immutable configuration",
            accepts_variable_provider_cost=config.settings.accepts_variable_research_cost,
        )

    try:
        state = advance(child, provider, approval_if_missing=episode_approval, exa_factory=exa_factory)
    except LineResearchRequired:
        if line is None:
            raise
        state = line(child, episode_approval)
    except MissingManifest as exc:
        raise ContractError("episode_research_job_not_prepared") from exc
    return checked_state(state)


def checked_state(state):
    if state["state"] == "completed":
        return state
    # A line whose provider is failing waits like a running hosted job and resumes from its journal.
    if state["state"] not in (
        "in_progress",
        "prepared",
        "result_processing_required",
        "provider_unavailable",
    ):
        raise ContractError("episode_research_" + state["state"])
    if state.get("operation_error"):
        raise ContractError("episode_research_" + state["operation_error"])
    return state


def terminal_question(questions):
    if not questions:
        raise ContractError("episode_material_request_has_no_concrete_question")
    if len(questions) == 1:
        return questions[0]
    return dict(
        question=research_text("materials", "episode_questions.question")
        + json.dumps(questions, ensure_ascii=False, indent=2, sort_keys=True),
        reason=research_text("materials", "episode_questions.reason"),
    )


def resolve_terminal(parent, writing_runner, progress, question, *, guard=lambda: None):
    from .material_requests import VERSION, resolve

    if question.get("contract") == VERSION:
        return resolve(parent, writing_runner, progress, question, guard)
    from podgen.runtime.editorial.contracts import WritingRunCommand

    run_id = UUID(progress["writing_run_id"])
    command = WritingRunCommand.model_validate(progress["writing_commands"][str(run_id)])
    materials = writing_runner.materials.load(command)
    resolver = writing_runner.materials.resolver(command, materials)
    operation = uuid5(parent.run_id, "terminal-material/1:" + digest(question))
    return resolver.resolve(
        "request_research",
        dict(
            question=question["question"],
            reason=question.get("why_needed") or question.get("reason") or question["question"],
        ),
        operation_id=operation,
        run_id=run_id,
        guard=guard,
    ).result


def source_loader(parent, version, research_id, client, guard, fallback):
    from podgen.research.exa.client import Client
    from podgen.research.exa.contents import VERSION, Contents
    from podgen.sources.acquisition.service import acquire_source

    if version != VERSION:
        raise ContractError("unsupported_source_loader")
    journal = ResearchJournal(parent.repo, parent.project, research_id)
    return Contents(journal, client or Client(), guard, fallback or acquire_source, source_key="result")


def _line_sources(child, writing_runner, progress, guard):
    """A line researcher can read text and pre-index pages during its model waits."""
    from podgen.research.materials.line_reader import RunSourceReader
    from podgen.runtime.editorial.contracts import WritingRunCommand
    from podgen.runtime.editorial.journal import WritingJournal
    from podgen.runtime.editorial.search import RunIndexer

    run_id = UUID(progress["writing_run_id"])
    journal = WritingJournal(child.repo, child.project)
    with journal.read_operation():
        manifest = journal.manifest(run_id)
        command = WritingRunCommand.model_validate(manifest["command"])
        materials = writing_runner.materials.load(command)
    resolver = writing_runner.materials.resolver(command, materials, manifest=manifest)
    indexer = RunIndexer.for_run(journal, materials, manifest)
    reader = RunSourceReader(
        resolver, resolver.store(run_id), guard, admitted=indexer.add if indexer is not None else None
    )
    return reader, indexer


def exa_agent(child, profile, inputs, progress, guard, client):
    from podgen.research.exa.agent import Agent
    from podgen.research.exa.client import Client
    from podgen.research.exa.contents import Contents
    from podgen.research.materials.directory import open_directory
    from podgen.runtime.editorial.contracts import WritingRunCommand
    from podgen.runtime.editorial.journal import WritingJournal

    transport = client or Client(profile.request_timeout_seconds)

    def retain_links(receipt_key, urls):
        # The provider has finished. Only its cited pages need intake.
        # The resuming writer owns text verification, search preparation and tool delivery.
        run_id = UUID(progress["writing_run_id"])
        journal = WritingJournal(child.repo, child.project)
        with journal.read_operation():
            manifest = journal.manifest(run_id)
            command = WritingRunCommand.model_validate(manifest["command"])
            if command.fixed_plan_input_ref is not None:
                child.repo.authorize_runtime(child.project, command.fixed_plan_input_ref)
        directory = open_directory(inputs.generation, child.project, command.author_ref, command.case_id)
        resolver = inputs.resolver(command, directory, manifest=manifest)
        resolver.acquire = Contents(child, transport, guard, resolver.acquire, source_key=receipt_key)
        return resolver.retain_links(resolver.store(run_id), urls, guard)

    return Agent(transport, retain_links)


def run_line(child, writing_runner, progress, approval, guard=lambda: None, *, client=None, sleep=None):
    from podgen.research.hosted.contracts import ResearchConfig
    from podgen.research.line.client import OpenAIResponses
    from podgen.research.line.engine import advance as advance_line

    reader, indexer = _line_sources(child, writing_runner, progress, guard)
    profile = ResearchConfig.model_validate(child.get("manifest")["config"]).profile
    return advance_line(
        child,
        client or OpenAIResponses(profile),
        reader,
        approval_if_missing=approval,
        guard=guard,
        indexer=indexer,
        **(dict(sleep=sleep) if sleep is not None else {}),
    )
