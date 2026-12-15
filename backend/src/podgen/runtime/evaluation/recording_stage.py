"""The draft of a dialogue episode recorded as a conversation: one root invocation, one physical turn per request.

Each turn is a durable physical turn of the `draft` invocation with its own request, count, receipt and
usage. A rerun rebuilds the conversation from saved turns: an already submitted turn reuses its archived
response, so completed paid work is never repeated. Only spoken paragraphs enter the script.
"""

import json
from copy import deepcopy
from uuid import uuid5

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.writing import author_plan, source_passages, story_planning
from podgen.writing.model_references import run_references
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.projection_versions import manifest_version
from podgen.writing.projections import role_payload
from podgen.writing.recording import (
    END,
    LISTENER,
    SILENT,
    TELLER,
    Conversation,
    RecordingSpec,
    data,
    parse_listener,
    parse_teller,
    teller_plan,
)
from podgen.writing.recording_opening import OPENING_ROLE, opening_format, opening_messages
from podgen.writing.recording_views import role_views

from . import model_turns
from .compiler import COMPILER_VERSION, validate_profile
from .contracts import RunFailure
from .profiles import load_profile
from .recording_recovery import RecordingRecovery
from .scripts import script_view
from .stage import StageResult
from .usage import attempt_usage, prior_attempt_usage
from .validation import validate_output

KEY = "conversation_recording"
# Earlier recordings start directly with a storyteller turn.
LEGACY_WIRE = dict(version="recorded-turns/1", end=END, silent=SILENT)
PRIVATE_BRIEF_WIRE = dict(version="recorded-turns/2", end=END, silent=SILENT)
TELLER_OPENING_WIRE = dict(version="recorded-turns/3", end=END, silent=SILENT)
PER_ROLE_CUE_WIRE = dict(version="recorded-turns/4", end=END, silent=SILENT)
WIRE = dict(version="recorded-turns/5", end=END, silent=SILENT)


def prompt_roles():
    """Pin exactly the roles the active recording format can call."""
    return TELLER, LISTENER, OPENING_ROLE


def pin(spec, prompt_refs):
    return dict(
        spec=spec.model_dump(mode="json"),
        prompt_refs=prompt_refs,
        wire=dict(WIRE),
        opening_format=opening_format(spec.hosts),
    )


def recording_input(pinned, prompts, views, conversation, role):
    if role == OPENING_ROLE:
        return prompts[role], opening_messages(conversation.spec.hosts, views[TELLER])
    wire = pinned["wire"]
    messages = conversation.messages(
        role,
        views[role],
        opening_direction=pinned["opening_direction"]
        if wire in (TELLER_OPENING_WIRE, PER_ROLE_CUE_WIRE)
        else None,
        listener_opening=pinned["listener_opening"] if wire == PER_ROLE_CUE_WIRE else None,
    )
    return prompts[role], messages


def turn_request(run_id, profile, instructions, messages, metadata, *, response_format=None):
    """One provider request for the opening exchange or an individual microphone."""
    validate_profile(profile, "draft")
    parameters = deepcopy(profile.generation_parameters)
    text = parameters.pop("text", {})
    text.pop("format", None)
    if response_format is not None:
        text["format"] = response_format
    return dict(
        model=profile.model_revision_or_alias,
        instructions=instructions,
        input=messages,
        max_output_tokens=profile.output_limit,
        text=text,
        tools=[],
        tool_choice="none",
        parallel_tool_calls=False,
        truncation="disabled",
        stream=False,
        metadata=dict(
            podgen_run_id=str(run_id), podgen_stage="draft", compiler_version=COMPILER_VERSION, **metadata
        ),
        **parameters,
    )


def execute_recording(*, journal, gateway, generation, command, manifest, materials, totals, guard, own_plan):
    from podgen.runtime.evaluation.invocation.tool_execution import account_usage

    pinned = manifest[KEY]
    spec = RecordingSpec.model_validate(pinned["spec"])
    if pinned["wire"] not in (LEGACY_WIRE, PRIVATE_BRIEF_WIRE, TELLER_OPENING_WIRE, PER_ROLE_CUE_WIRE, WIRE):
        raise ContractError("recording_wire_changed")
    profile = load_profile(generation, command.project_id, command.writer_profile_ref, "draft")
    prompts = {
        role: generation.get(command.project_id, ArtifactRef.model_validate(ref)).payload["template"]
        for role, ref in pinned["prompt_refs"].items()
    }
    plan = own_plan["accepted_plan"] if own_plan else materials.fixed.plan.model_dump(mode="json")
    # The teller receives the writer's draft view of the research; it has no tools to page further.
    from . import source_tool_contract
    from .research_annex import attach as attach_annex
    from .research_annex import restore as restore_annex

    tools = source_tool_contract.from_manifest(manifest)
    navigation = source_tool_contract.catalog_view(tools, recording=True)
    restore_annex(journal, command.run_id, materials)
    teller_base = role_payload(
        "draft",
        materials,
        projection_version=manifest_version(manifest),
        approved_plan=teller_plan(plan),
        plan_selection_contract=selection_from_manifest(manifest),
        author_plan_handoff=author_plan.from_manifest(manifest),
        author_source_excerpts=source_passages.from_manifest(manifest),
        research_navigation=navigation,
    )
    if story_planning.from_manifest(manifest):
        # A story plan describes its narrator, not these hosts; who they are comes from `hosts`.
        teller_base["story"].pop("speaker_contributions", None)
    if navigation:
        attach_annex(teller_base, materials, plan)
    references = run_references(materials, manifest)
    if references is not None:  # model-facing labels replace technical identities, as for the writer
        teller_base = references.translate(teller_base)
    conversation = Conversation(
        spec,
        plan,
        single_opening_turn=pinned["wire"] not in (LEGACY_WIRE, WIRE),
        shared_opening=pinned["wire"] == WIRE,
    )
    views = (
        role_views(teller_base, spec)
        if pinned["wire"] == PRIVATE_BRIEF_WIRE
        else {
            TELLER: data(teller_base, spec),
            LISTENER: data(dict(output_language=materials.output_language), spec),
        }
    )

    def request(role, conversation, index, root_id):
        metadata = dict(
            podgen_invocation_id=str(uuid5(root_id, f"recording-turn:{index}")),
            podgen_source_turn=str(index),
            podgen_recording_role=role,
        )
        instructions, messages = recording_input(pinned, prompts, views, conversation, role)
        return turn_request(
            command.run_id,
            profile,
            instructions,
            messages,
            metadata,
            response_format=pinned["opening_format"] if role == OPENING_ROLE else None,
        )

    root = journal.invocation(command.run_id, "draft")
    if root is None:
        context = dict(
            manifest_ref=RuntimeRef(
                record_kind="context_assembly", record_id=uuid5(command.run_id, "manifest")
            ).model_dump(mode="json"),
            profile_ref=command.writer_profile_ref.model_dump(mode="json"),
            prompt_ref=pinned["prompt_refs"][conversation.first_role],
            materials_hash=manifest["materials_hash"],
            compiler_version=COMPILER_VERSION,
            recording=KEY,
            role_input_contract=command.input_contract,
        )
        if "role_projection_version" in manifest:
            context["role_projection_version"] = manifest["role_projection_version"]
        if own_plan is not None:
            context.update(
                accepted_plan_ref=own_plan["accepted_plan_ref"],
                planning_clearance_ref=own_plan["planning_clearance_ref"],
            )
        first = request(conversation.first_role, conversation, 0, uuid5(command.run_id, "invocation:draft"))
        root = journal.prepare(command.run_id, "draft", first, context)
    prior = prior_attempt_usage(journal, root, profile) if root["parent_invocation_id"] else {}
    if root["status"] != "completed":
        if root["status"] in ("failed", "validation_failed", "outcome_unknown"):
            raise RunFailure(
                "invocation_requires_new_attempt_or_reconciliation",
                run_id=command.run_id,
                invocation_id=root["invocation_id"],
            )
        available_totals = {key: value + prior.get(key, 0) for key, value in totals.items()}
        output = _record(
            journal,
            gateway,
            command,
            profile,
            conversation,
            root,
            request,
            available_totals,
            guard,
            account_usage,
        )
        record = dict(
            contract="writing-evaluation-output-v1",
            run_id=str(command.run_id),
            stage="draft",
            invocation_id=str(root["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=root["request_record_id"]
            ).model_dump(mode="json"),
            output=output,
            attempt_index=root["attempt_index"],
            parent_invocation_id=str(root["parent_invocation_id"]) if root["parent_invocation_id"] else None,
            repair_choices=None,
            parent_script_ref=None,
            spoken_view=script_view(root["invocation_id"], output, None),
            accepted_plan_ref=own_plan["accepted_plan_ref"] if own_plan is not None else None,
            recording=dict(contract=spec.contract, hosts_revision_id=str(spec.hosts.revision_id)),
            semantic_acceptance=False,
            production_ready=False,
        )
        output_ref = journal.record(record, record_id=uuid5(root["invocation_id"], "output"))
        journal.transition(journal.invocation(command.run_id, "draft"), "completed", output_ref=output_ref)
    saved = journal.invocation(command.run_id, "draft")
    output = journal.output(saved)["output"]
    used = attempt_usage(journal, saved, profile.output_limit)
    return StageResult(
        output,
        RuntimeRef(record_kind="tool_execution", record_id=saved["output_record_id"]),
        used["input"] + prior.get("input", 0),
        used["output"] + prior.get("output", 0),
    )


def _record(journal, gateway, command, profile, conversation, root, request, totals, guard, account):
    from podgen.runtime.models.contracts import WireReply

    from .source_tool_recovery import turn_input_policy
    from .turn_ledger import TurnLedger

    original_record = journal.read(
        RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"])
    )
    manifest_snapshot = journal.manifest(root["run_id"])
    input_policy = turn_input_policy(journal, root)
    history = model_turns.EventHistory(journal, root)
    ledger = TurnLedger(journal, root, profile.output_limit, history)
    recovery = RecordingRecovery(journal, root)
    role = conversation.first_role
    for index in range(conversation.spec.max_turns):
        guard()
        body = recovery.request(index, request(role, conversation, index, recovery.owner(index)))
        response = recovery.response(index, body)
        if response is not None:
            role = _accept_turn(gateway, root, conversation, role, response)
            if conversation.finished:
                raise ContractError("recording_recovery_prefix_already_finished")
            continue
        turn_journal = model_turns.TurnJournal(journal, root, index, history=history, ledger=ledger)
        turn, prepared_phase, snapshot = turn_journal.stage_prepare(body, original_record=original_record)
        prior = ledger.before(index)
        physical = type(gateway)(
            turn_journal,
            gateway.provider_factory,
            sleep=gateway.sleep,
            poll_seconds=gateway.poll_seconds,
            total_input_ceiling=gateway.total_input_ceiling,
            cost_limit_microusd=gateway.cost_limit_microusd,
        )
        try:
            response = physical.invoke_once(
                turn,
                profile,
                limits=command.limits,
                totals=dict(
                    input=totals["input"] + prior["input"], output=totals["output"] + prior["output"]
                ),
                guard=guard,
                full_response=True,
                prepared_phase=prepared_phase,
                request_snapshot=snapshot,
                manifest_snapshot=manifest_snapshot,
                input_limits=input_policy.get(index, input_policy[None]),
            )
        except RunFailure as error:
            account(journal, root, profile, history, ledger=ledger)
            journal.transition(root, model_turns.rows(journal, root)[-1]["status"])
            raise RunFailure(error.code, run_id=root["run_id"], invocation_id=root["invocation_id"]) from None
        usage = account(journal, root, profile, history, ledger=ledger)
        role = _accept_turn(gateway, root, conversation, role, response)
        if conversation.finished:
            script = validate_output(
                "draft",
                json.dumps(conversation.script(), ensure_ascii=False),
                speaker_labels=[host.speaker_id for host in conversation.spec.hosts.hosts],
            )
            final = deepcopy(response)
            final["metadata"] = journal.request(root)["metadata"]
            final["usage"] = dict(
                input_tokens=usage["input"], output_tokens=None if usage["unknown"] else usage["known_output"]
            )
            phase = journal.publication(root)
            if not history.of_kind("source_tools_final_response"):
                phase.event(
                    "source_tools_final_response",
                    reply=WireReply(json.dumps(final, ensure_ascii=False, allow_nan=False).encode()),
                    data=dict(
                        provider_response_id=final["id"], turn_index=index, turn_id=str(turn["invocation_id"])
                    ),
                )
            phase.transition(
                "response_completed",
                provider_id=final["id"],
                input_tokens=usage["input"],
                output_tokens=None if usage["unknown"] else usage["known_output"],
            )
            phase.commit()
            return script
    gateway._fail(root, "recording_turn_limit_exceeded", status="validation_failed")


def _accept_turn(gateway, root, conversation, role, response):
    if response.get("incomplete_details") or response.get("status") not in (None, "completed"):
        gateway._fail(root, "recording_turn_incomplete", status="validation_failed")
    try:
        text = gateway._output_text(root, response)
        return accept_speech(conversation, role, text)
    except (ContractError, ValueError) as error:
        gateway._fail(root, getattr(error, "code", str(error)), status="validation_failed")


def accept_speech(conversation, role, text):
    if role == OPENING_ROLE:
        opening = validate_output(
            "draft", text, speaker_labels=[host.speaker_id for host in conversation.spec.hosts.hosts]
        )
        conversation.opening_output(opening["utterances"])
    elif role == TELLER:
        conversation.teller_output(parse_teller(text, conversation.budgets))
    else:
        conversation.listener_output(parse_listener(text))
    return LISTENER if conversation.listener_due else TELLER
