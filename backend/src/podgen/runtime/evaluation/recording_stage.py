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
from podgen.writing import author_plan, prompt_cache, source_passages
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.projection_versions import manifest_version
from podgen.writing.projections import role_payload
from podgen.writing.recording import (
    LISTENER,
    LISTENER_SCHEMA,
    TELLER,
    TELLER_SCHEMA,
    Conversation,
    RecordingSpec,
    payload,
    teller_plan,
)

from . import model_turns
from .compiler import COMPILER_VERSION, response_request
from .contracts import RunFailure
from .profiles import load_profile
from .scripts import script_view
from .stage import StageResult
from .usage import attempt_usage
from .validation import validate_output

KEY = "conversation_recording"
SCHEMAS = {TELLER: TELLER_SCHEMA, LISTENER: LISTENER_SCHEMA}


def pin(spec, prompt_refs):
    return dict(
        spec=spec.model_dump(mode="json"), prompt_refs=prompt_refs, response_schemas=deepcopy(SCHEMAS)
    )


def _parse(role, text):
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        raise ContractError("recording_output_not_json") from None
    keys = set(SCHEMAS[role]["required"])
    if not isinstance(value, dict) or set(value) != keys:
        raise ContractError("recording_output_shape_mismatch")
    if role == TELLER and (
        not isinstance(value["paragraphs"], list)
        or not value["paragraphs"]
        or any(not isinstance(p, dict) or not str(p.get("text", "")).strip() for p in value["paragraphs"])
    ):
        raise ContractError("recording_teller_paragraphs_invalid")
    return value


def execute_recording(*, journal, gateway, generation, command, manifest, materials, totals, guard, own_plan):
    from podgen.runtime.models.tool_gateway import _account

    pinned = manifest[KEY]
    spec = RecordingSpec.model_validate(pinned["spec"])
    if pinned["response_schemas"] != SCHEMAS:
        raise ContractError("recording_schema_changed")
    profile = load_profile(generation, command.project_id, command.writer_profile_ref, "draft")
    prompts = {
        role: generation.get(command.project_id, ArtifactRef.model_validate(ref)).payload["template"]
        for role, ref in pinned["prompt_refs"].items()
    }
    plan = own_plan["accepted_plan"] if own_plan else materials.fixed.plan.model_dump(mode="json")
    teller_base = role_payload(
        "draft",
        materials,
        projection_version=manifest_version(manifest),
        approved_plan=teller_plan(plan),
        plan_selection_contract=selection_from_manifest(manifest),
        author_plan_handoff=author_plan.from_manifest(manifest),
        author_source_excerpts=source_passages.from_manifest(manifest),
    )
    listener_base = dict(output_language=materials.output_language)
    layout = prompt_cache.from_manifest(manifest)

    def request(role, conversation, index, root_id):
        base = teller_base if role == TELLER else listener_base
        body = response_request(
            command.run_id,
            "draft",
            profile,
            payload(base, spec, conversation, role),
            prompts[role],
            SCHEMAS[role],
            prompt_cache_layout=layout if role == TELLER else None,
        )
        body["metadata"]["podgen_invocation_id"] = str(uuid5(root_id, f"recording-turn:{index}"))
        body["metadata"]["podgen_source_turn"] = str(index)
        body["metadata"]["podgen_recording_role"] = role
        return body

    root = journal.invocation(command.run_id, "draft")
    if root is None:
        context = dict(
            manifest_ref=RuntimeRef(
                record_kind="context_assembly", record_id=uuid5(command.run_id, "manifest")
            ).model_dump(mode="json"),
            profile_ref=command.writer_profile_ref.model_dump(mode="json"),
            prompt_ref=pinned["prompt_refs"][TELLER],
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
        first = request(TELLER, Conversation(spec, plan), 0, uuid5(command.run_id, "invocation:draft"))
        root = journal.prepare(command.run_id, "draft", first, context)
    if root["status"] != "completed":
        if root["status"] in ("failed", "validation_failed", "outcome_unknown"):
            raise RunFailure(
                "invocation_requires_new_attempt_or_reconciliation",
                run_id=command.run_id,
                invocation_id=root["invocation_id"],
            )
        output = _record(
            journal, gateway, command, profile, spec, plan, root, request, totals, guard, _account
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
            parent_invocation_id=None,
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
        used["input"],
        used["output"],
    )


def _record(journal, gateway, command, profile, spec, plan, root, request, totals, guard, account):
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
    conversation = Conversation(spec, plan)
    role = TELLER
    for index in range(spec.max_turns):
        guard()
        body = request(role, conversation, index, root["invocation_id"])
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
        if response.get("incomplete_details") or response.get("status") not in (None, "completed"):
            gateway._fail(root, "recording_turn_incomplete", status="validation_failed")
        try:
            output = _parse(role, gateway._output_text(root, response))
            if role == TELLER:
                conversation.teller_output(output)
                needs_teller = False
            else:
                needs_teller = conversation.listener_output(output)
        except (ContractError, ValueError) as error:
            gateway._fail(root, getattr(error, "code", str(error)), status="validation_failed")
        if conversation.finished:
            script = validate_output(
                "draft",
                json.dumps(conversation.script(), ensure_ascii=False),
                speaker_labels=[host.speaker_id for host in spec.hosts.hosts],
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
        role = TELLER if needs_teller else LISTENER if conversation.listener_due else TELLER
    gateway._fail(root, "recording_turn_limit_exceeded", status="validation_failed")
