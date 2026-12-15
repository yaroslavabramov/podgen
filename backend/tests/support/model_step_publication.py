"""Shared model step publication test inputs and helpers."""

from types import SimpleNamespace
from uuid import uuid4

from podgen.runtime.evaluation import model_turns
from podgen.runtime.evaluation.contracts import WritingRunCommand, command_payload
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile


def create_run(repo, scope, *, source_tool_contract=None):
    journal = EvaluationJournal(repo, scope[0])
    profile_ref = create_profile(repo, scope[0], model="gpt-6.1-sol", context_limit=100000).ref
    author = journal.record(dict(contract="synthetic-input/1"), kind="user_input")
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=scope[0],
        actor_id=repo.actor_id,
        case_id="phase-test",
        author_ref=author,
        writer_profile_ref=profile_ref,
        reviewer_profile_ref=profile_ref,
    )
    manifest = dict(command=command_payload(command))
    if source_tool_contract is not None:
        manifest["source_tool_contract"] = source_tool_contract
    journal.create_run(command, manifest)
    return journal, command, manifest


def setup(repo, scope, *, context=None, source_tool_contract=None):
    journal, command, manifest = create_run(repo, scope, source_tool_contract=source_tool_contract)
    body = dict(
        model="synthetic-model",
        metadata={},
        instructions="Synthetic task",
        input=[],
        text=dict(format=dict(schema={})),
    )
    root = journal.prepare(
        command.run_id,
        "draft",
        body,
        dict(context or {}, profile_ref=command.writer_profile_ref.model_dump(mode="json")),
    )
    history = model_turns.EventHistory(journal, root)
    turn_journal = model_turns.TurnJournal(journal, root, 0, history=history)
    turn, phase, snapshot = turn_journal.stage_prepare(
        body,
        pending_events=[
            ("source_context_plan", dict(turn_index=0, conversation_hash="synthetic", checkpoint=False))
        ],
    )
    profile = SimpleNamespace(
        provider="openai",
        api_family="responses",
        adapter_version="openai-responses-v1",
        model_revision_or_alias=body["model"],
        context_limit=100000,
        output_limit=1000,
        timeout_policy={},
        generation_parameters={},
    )
    limits = SimpleNamespace(max_total_input_tokens=1000000, max_total_output_tokens=1000000)
    return journal, root, turn_journal, turn, phase, snapshot, manifest, profile, limits, history


def run(gateway, turn, profile, limits, **options):
    return gateway.invoke_once(
        turn,
        profile,
        limits=limits,
        totals=dict(input=0, output=0),
        guard=lambda: None,
        full_response=True,
        **options,
    )
