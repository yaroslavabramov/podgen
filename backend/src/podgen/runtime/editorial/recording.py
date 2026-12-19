"""A dialogue draft recorded as a conversation between the two hosts."""

import json
from copy import deepcopy
from dataclasses import dataclass
from uuid import UUID, uuid5

import podgen.runtime.editorial.turns as model_turns
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial.contracts import RunFailure, run_manifest_ref
from podgen.runtime.editorial.drafting import StageResult, script_view
from podgen.runtime.editorial.profiles import load_assignment
from podgen.runtime.editorial.turns import attempt_usage, lineage, prior_attempt_usage, resume_lineage
from podgen.runtime.editorial.workflow import load_unique_json, validate_output
from podgen.runtime.requests.compiler import COMPILER_VERSION, validate_profile
from podgen.writing import story_planning
from podgen.writing.model_references import run_references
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


@dataclass(frozen=True)
class SavedTurn:
    owner_id: UUID
    row: dict


class RecordingRecovery:
    def __init__(self, journal, root):
        self.journal, self.root = journal, root
        self.saved, self.replacements = {}, {}
        if root["parent_invocation_id"] is None:
            return

        attempts = lineage(journal, root)
        start_turn, source_results = resume_lineage(journal, attempts)
        if source_results:
            raise Conflict("recording_recovery_has_source_results")
        first = 0
        for parent, child in zip(attempts, attempts[1:], strict=False):
            replacement = journal.request(child)
            stop = int(replacement["metadata"]["podgen_source_turn"])
            if not first <= stop <= start_turn:
                raise Conflict("recording_recovery_turn_order_changed")
            self.replacements[child["invocation_id"]] = stop, replacement
            self._retain(parent, first, stop)
            first = stop
        if len(self.saved) != start_turn:
            raise Conflict("recording_recovery_prefix_missing")

    def _retain(self, owner, first, stop):
        if first == stop:
            return
        rows = {row["turn_index"]: row for row in model_turns.rows(self.journal, owner)}
        for index in range(first, stop):
            row = rows.get(index)
            if not row or row["status"] != "response_completed" or not row.get("response_record_id"):
                raise Conflict("recording_recovery_prefix_missing")
            self.saved[index] = SavedTurn(owner["invocation_id"], row)

    def owner(self, index):
        saved = self.saved.get(index)
        return saved.owner_id if saved else self.root["invocation_id"]

    def request(self, index, regenerated):
        replacement = self.replacements.get(self.owner(index))
        if replacement is None or index != replacement[0]:
            return regenerated
        _, body = replacement
        original = {key: value for key, value in body.items() if key != "metadata"}
        if original != {key: value for key, value in regenerated.items() if key != "metadata"} or any(
            body["metadata"].get(key) != regenerated["metadata"].get(key)
            for key in ("podgen_recording_role", "podgen_source_turn")
        ):
            raise Conflict("recording_recovery_request_changed")
        return body

    def response(self, index, body):
        saved = self.saved.get(index)
        if saved is None:
            return None
        row = saved.row
        with self.journal.read_operation():
            if self.journal.request(row) != body:
                raise Conflict("recording_recovery_request_changed")
            response = load_unique_json(self.journal.last_response(row))
        if response.get("id") != row["provider_response_id"]:
            raise Conflict("recording_recovery_receipt_owner_mismatch")
        return response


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
    pinned = manifest[KEY]
    spec = RecordingSpec.model_validate(pinned["spec"])
    if pinned["wire"] not in (LEGACY_WIRE, PRIVATE_BRIEF_WIRE, TELLER_OPENING_WIRE, PER_ROLE_CUE_WIRE, WIRE):
        raise ContractError("recording_wire_changed")
    profile, prompts = load_assignment(
        generation, command.project_id, command.writer_profile_ref, "draft", pinned["prompt_refs"]
    )
    plan = own_plan["accepted_plan"] if own_plan else materials.fixed.plan.model_dump(mode="json")
    # The teller receives the writer's draft view of the research; it has no tools to page further.
    from podgen.runtime.editorial.plans import restore as restore_annex
    from podgen.runtime.requests import source_tool_contract
    from podgen.runtime.requests.research_annex import attach as attach_annex

    tools = manifest.get(source_tool_contract.KEY)
    navigation = source_tool_contract.catalog_view(tools, recording=True)
    restore_annex(journal, command.run_id, materials, manifest)
    teller_base = role_payload(
        "draft",
        materials,
        projection_version=manifest_version(manifest),
        approved_plan=teller_plan(plan),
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
            manifest_ref=run_manifest_ref(command.run_id).model_dump(mode="json"),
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
    prior = prior_attempt_usage(journal, root, profile, manifest=manifest)
    if root["status"] != "completed":
        if root["status"] in ("failed", "validation_failed", "outcome_unknown"):
            raise RunFailure(
                "invocation_requires_new_attempt_or_reconciliation",
                run_id=command.run_id,
                invocation_id=root["invocation_id"],
            )
        available_totals = {key: value + prior.get(key, 0) for key, value in totals.items()}
        output, response = _record(
            journal,
            gateway,
            command,
            profile,
            conversation,
            root,
            request,
            available_totals,
            guard,
            manifest,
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
        root = journal.complete(record, response=response)
    else:
        record = journal.output(root)
    used = attempt_usage(journal, root, profile.output_limit, manifest=manifest)
    return StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=root["output_record_id"]),
        used["input"] + prior["input"],
        used["output"] + prior["output"],
    )


def _record(journal, gateway, command, profile, conversation, root, request, totals, guard, manifest):

    from podgen.runtime.editorial.invocation.turns import ModelTurns

    original_record = journal.read(
        RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"])
    )
    turns = ModelTurns(
        gateway,
        root,
        profile,
        limits=command.limits,
        totals=totals,
        guard=guard,
        manifest=manifest,
        original_record=original_record,
    )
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
        response = turns.invoke(index, body)
        role = _accept_turn(gateway, root, conversation, role, response)
        if conversation.finished:
            script = validate_output(
                "draft",
                json.dumps(conversation.script(), ensure_ascii=False),
                speaker_labels=[host.speaker_id for host in conversation.spec.hosts.hosts],
            )
            return script, turns.finish()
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
