"""Own-plan planning: the planner, plan reviews and revisions until a plan is accepted."""

from dataclasses import dataclass
from uuid import uuid5

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.contracts import RunFailure, run_manifest_ref
from podgen.runtime.editorial.drafting import StageResult
from podgen.runtime.editorial.plans import clearance_ref, decision_ref, has_blocking_requests, record
from podgen.runtime.editorial.profiles import stage_assignment
from podgen.runtime.editorial.turns import StageCompletion, prior_attempt_usage
from podgen.runtime.editorial.workflow import load_unique_json, output_model, profile_for
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.compiler import response_request
from podgen.writing import prompt_cache, story_planning
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.plan_editing import BLIND, DIRECT, JUDGMENT, ORDINARY, POLISH, VERSION, polish
from podgen.writing.plan_editing.readings import (
    IndependentReading,
    RecheckedOrdinary,
    combine,
    direct,
    observations,
    qualify,
)
from podgen.writing.plan_editing.recheck import comparison, verify_review, wire_comparison
from podgen.writing.plan_views import candidate_view
from podgen.writing.projection_versions import CURRENT, manifest_version


def request(run_id, stage, profile, language, candidate, instructions, schema, inputs, references, policy):
    payload = {"output_language": language, "plan": candidate["plan"], **inputs}
    if "editorial_notes" in candidate:
        payload["editorial_notes"] = candidate["editorial_notes"]
    history = payload.pop("revision_check", None)
    if references:
        payload = references.translate(payload)
    if history is not None:
        payload["revision_check"] = wire_comparison(history, references)
    return response_request(
        run_id, stage, profile, payload, instructions, schema, messages_tool_policy=policy
    )


def interpret(stage, raw, wire_candidate, inputs):
    """Result is still model-facing here. Persist the complete raw reply separately."""
    if stage in BLIND:
        reading = IndependentReading.model_validate(raw)
        reading.verify(wire_candidate)
        return reading.model_dump(mode="json")
    if stage in JUDGMENT:
        blind = {"findings": [r["observation"] for r in inputs["independent_current_reading"]]}
        tasks = inputs.get("revision_check", {}).get("assignments", [])
        return qualify(raw, wire_candidate, blind, tasks)
    if stage in ORDINARY[1:]:
        return verify_review(
            RecheckedOrdinary.model_validate(raw).model_dump(mode="json"),
            candidate=wire_candidate,
            role="ordinary",
            tasks=inputs["revision_check"]["assignments"],
        )
    if stage == POLISH:
        result = polish.apply(wire_candidate, inputs["authorized_fields"], raw)
        # An honest refusal to make the requested local edit is a completed provider response.
        return result if result is not None else {"complete": False, "reason": raw["reason"]}
    return raw


@dataclass(frozen=True)
class Assessment:
    candidate: dict
    candidate_ref: dict
    record: dict
    ref: dict

    @property
    def tasks(self):
        return self.record["assignments"]

    @property
    def output(self):
        return self.record["output"]

    def history(self, after, role):
        return comparison(self.candidate, after, self.tasks, self.record[role], role)


def assess(call, journal, run_id, index, candidate, candidate_ref, previous=None, *, policy=VERSION):
    general_inputs = {"revision_check": previous.history(candidate, "ordinary")} if previous else {}
    base = {"candidate": candidate, "candidate_ref": candidate_ref}
    history_ref = previous.ref if previous else None
    ordinary, ordinary_ref = call(
        ORDINARY[index],
        **base,
        editorial_inputs=general_inputs,
        dependencies={"previous_review": history_ref},
    )
    blind_ref = judgment_ref = None
    qualified = {"decision": "accept", "findings": []}
    if ordinary["decision"] != "needs_research":
        blind, blind_ref = call(BLIND[index], **base)
        if policy == DIRECT:
            qualified = direct(blind, final=index == len(ORDINARY) - 1)
        old_tasks = previous.tasks if previous else []
        if policy != DIRECT and (
            blind["findings"] or any(row["reading"] == "qualifications" for row in old_tasks)
        ):
            inputs = {"independent_current_reading": observations(blind)}
            if previous:
                inputs["revision_check"] = previous.history(candidate, "qualifications")
            qualified, judgment_ref = call(
                JUDGMENT[index],
                **base,
                editorial_inputs=inputs,
                dependencies={"previous_review": history_ref, "independent_reading": blind_ref},
            )
    combined, tasks = combine(ordinary, qualified)
    ref = decision_ref(ordinary_ref)
    record = dict(
        contract=policy,
        run_id=str(run_id),
        stage=ORDINARY[index],
        candidate_plan_ref=candidate_ref,
        candidate_plan_hash=digest(candidate),
        previous_review_ref=history_ref,
        ordinary_ref=ordinary_ref,
        independent_ref=blind_ref,
        judgment_ref=judgment_ref,
        ordinary=ordinary,
        qualifications=qualified,
        assignments=tasks,
        output=combined,
    )
    journal.record(record, record_id=ref.record_id)
    return Assessment(candidate, candidate_ref, record, ref.model_dump(mode="json"))


def run(call, journal, command, manifest, materials):
    from podgen.runtime.editorial.contracts import RunFailure
    from podgen.runtime.editorial.plans import has_blocking_requests
    from podgen.writing.plan_editing import POLISH
    from podgen.writing.plan_editing.polish import fields

    def ready(candidate):
        if has_blocking_requests(candidate):
            raise RunFailure("planning_needs_research", run_id=command.run_id)

    policy = command.plan_editorial_policy
    if command.planning_parent_run_id is None:
        candidate, candidate_ref = call("plan")
        ready(candidate)
        assessment = assess(call, journal, command.run_id, 0, candidate, candidate_ref, policy=policy)
    else:
        from podgen.runtime.editorial.plans import verify

        seed, record = verify(journal, command, manifest, materials)
        binding = manifest["planning_continuation"]
        assessment = Assessment(
            seed["output"], binding["candidate_plan_ref"], record, binding["plan_review_ref"]
        )
    if assessment.output["decision"] == "revise" and command.max_plan_revisions:
        candidate, candidate_ref = call(
            "plan-revise",
            candidate=assessment.candidate,
            candidate_ref=assessment.candidate_ref,
            review=assessment.output,
            review_ref=assessment.ref,
        )
        ready(candidate)
        assessment = assess(
            call, journal, command.run_id, 1, candidate, candidate_ref, assessment, policy=policy
        )
        tasks = assessment.tasks
        if (
            assessment.output["decision"] == "revise"
            and tasks
            and all(t["reading"] == "qualifications" for t in tasks)
        ):
            locations = fields(candidate, tasks)
            if locations:
                edited, edited_ref = call(
                    POLISH,
                    candidate=candidate,
                    candidate_ref=candidate_ref,
                    review=assessment.output,
                    review_ref=assessment.ref,
                    editorial_inputs={"authorized_fields": locations, "assignments": tasks},
                )
                if edited.get("complete") is not False:
                    assessment = assess(
                        call, journal, command.run_id, 2, edited, edited_ref, assessment, policy=policy
                    )
    return assessment.candidate, assessment.candidate_ref, assessment.output, assessment.ref


def interpret_response(stage, reply, command, manifest, materials, references, candidate, editorial_inputs):
    wire_output = reply
    if command.plan_editorial_policy:
        wire_candidate = references.translate(candidate) if references and candidate else candidate
        wire_output = interpret(stage, reply, wire_candidate, editorial_inputs)
    output = references.translate(wire_output, inbound=True) if references else wire_output
    if stage in (*BLIND, *JUDGMENT) or (stage == POLISH and output.get("complete") is False):
        return wire_output, output
    projection = manifest_version(manifest)
    model = output_model(stage, projection_version=projection)
    wire = model.model_validate(wire_output)
    parsed = model.model_validate(output) if references else wire
    if command.plan_editorial_policy and stage in ORDINARY and parsed.decision == "revise":
        if not any(f.priority in ("blocking", "important") for f in parsed.findings):
            raise ValueError("plan_review_revision_requires_mandatory_finding")
    validate_planning(
        parsed,
        stage,
        materials.material_catalog,
        candidate,
        story_planning.speaker_labels(materials.speaker_labels, story_planning.from_manifest(manifest)),
        projection_version=projection,
    )
    return wire.model_dump(mode="json"), parsed.model_dump(mode="json")


def validate_planning(parsed, stage, catalog, candidate, speakers, *, projection_version=CURRENT):
    if stage.startswith("plan-review"):
        from podgen.writing.planning_versions import planning_snapshot

        parsed.validate_against(
            planning_snapshot(candidate_view(candidate, projection_version=projection_version)),
            material_locators=catalog,
        )
    else:
        parsed.validate_against(material_locators=catalog, speaker_ids=speakers)


_LOAD_REFERENCES = object()


def _legacy_payload(stage, materials, manifest, candidate, candidate_ref, candidate_hash, review, review_ref):
    payload = dict(
        contract="own-plan-evaluation-v1",
        stage=stage,
        plan_mode="own-plan",
        author_materials=materials.as_payload(),
        output_language=manifest["output_language"],
    )
    if candidate is not None:
        payload.update(
            candidate_plan=candidate, candidate_plan_ref=candidate_ref, candidate_plan_hash=candidate_hash
        )
        if (
            stage.startswith("plan-review")
            and manifest.get("plan_review_target_catalog") == "planning-output-pointers-v1"
        ):
            from podgen.writing.plan_targets import allowed_review_targets

            payload.update(
                review_target_root="PlanningOutput inside candidate_plan; omit the enclosing /candidate_plan prefix.",
                allowed_review_targets=allowed_review_targets(candidate),
            )
    if review is not None:
        payload.update(plan_review=review, plan_review_ref=review_ref)
    return payload


def execute_planning_stage(
    stage,
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    totals,
    guard,
    candidate=None,
    candidate_ref=None,
    review=None,
    review_ref=None,
    editorial_inputs=None,
    dependencies=None,
    references=_LOAD_REFERENCES,
):
    from podgen.writing.plan_editing import DEDICATED, POLISH, contract

    editorial_inputs = editorial_inputs or {}
    if references is _LOAD_REFERENCES:
        references = (
            run_references(materials, manifest)
            if command.input_contract == "editorial-role-packets/1"
            else None
        )
    candidate_hash = digest(candidate) if candidate is not None else None
    profile_ref = profile_for(command, stage)
    context = dict(
        manifest_ref=run_manifest_ref(command.run_id).model_dump(mode="json"),
        profile_ref=profile_ref.model_dump(mode="json"),
        prompt_ref=manifest["prompt_refs"][stage],
        materials_hash=manifest["materials_hash"],
        candidate_plan_ref=candidate_ref,
        candidate_plan_hash=candidate_hash,
        plan_review_ref=review_ref,
    )
    if command.plan_editorial_policy and (editorial_inputs or dependencies):
        context["plan_editing"] = {"dependencies": dependencies or {}, "input_hash": digest(editorial_inputs)}
    if command.input_contract == "editorial-role-packets/1":
        context["role_input_contract"] = command.input_contract
        if "role_projection_version" in manifest:
            context["role_projection_version"] = manifest["role_projection_version"]
    if references is not None:
        context[CATALOG_KEY] = references.as_payload()
    invocation, profile, prompts = stage_assignment(
        journal, generation, command, profile_ref, stage, context["prompt_ref"]
    )
    if invocation is None:
        schema = manifest["response_schemas"][stage]
        if command.plan_editorial_policy:
            schema = contract.bind(stage, schema, editorial_inputs)
        if command.plan_editorial_policy and stage in DEDICATED:
            body = request(
                command.run_id,
                stage,
                profile,
                manifest["output_language"],
                candidate,
                prompts[stage],
                schema,
                editorial_inputs,
                references,
                tool_policy(manifest, stage),
            )
        elif command.input_contract == "editorial-role-packets/1":
            from podgen.runtime.requests.role_request import compile_role_request

            body = compile_role_request(
                command.run_id,
                stage,
                profile,
                materials,
                prompts[stage],
                schema,
                projection_version=manifest_version(manifest),
                reference_catalog=references,
                prompt_cache_layout=prompt_cache.from_manifest(manifest),
                story_planning=story_planning.from_manifest(manifest),
                source_tool_contract=manifest.get(source_tool_contract.KEY),
                messages_tool_policy=tool_policy(manifest, stage),
                candidate=candidate,
                plan_review=review,
                plan_revision_check=editorial_inputs.get("revision_check"),
            )
        else:
            body = response_request(
                command.run_id,
                stage,
                profile,
                _legacy_payload(
                    stage, materials, manifest, candidate, candidate_ref, candidate_hash, review, review_ref
                ),
                prompts[stage],
                schema,
                messages_tool_policy=tool_policy(manifest, stage),
            )
        invocation = journal.prepare_initial(command.run_id, stage, body, context)
    saved_request = journal.request_record(invocation)
    if saved_request["context"] != context:
        raise ContractError("planning_request_binding_mismatch")
    prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
    charged = {key: totals[key] + prior[key] for key in ("input", "output")}
    if invocation["status"] != "completed":
        completion = StageCompletion(journal, invocation)
        raw = gateway.invoke(
            invocation,
            profile,
            limits=command.limits,
            totals=charged,
            guard=guard,
            manifest_snapshot=manifest,
            completion=completion,
        )
        try:
            reply = load_unique_json(raw)
            wire_output, output = interpret_response(
                stage, reply, command, manifest, materials, references, candidate, editorial_inputs
            )
        except (ValidationError, ValueError, ContractError) as error:
            completion.reject(code=getattr(error, "code", "planning_output_validation_failed"))
            raise RunFailure(
                getattr(error, "code", "planning_output_validation_failed"),
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        record = dict(
            contract="writing-evaluation-output-v1",
            run_id=str(command.run_id),
            stage=stage,
            invocation_id=str(invocation["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
            output=output,
            candidate_plan_ref=candidate_ref,
            candidate_plan_hash=candidate_hash,
            plan_review_ref=review_ref,
            candidate_id=str(uuid5(invocation["invocation_id"], "plan-candidate"))
            if stage in ("plan", "plan-revise", POLISH)
            else None,
            semantic_acceptance=False,
            production_ready=False,
        )
        if dependencies:
            record["review_dependencies"] = dependencies
        if command.plan_editorial_policy and wire_output != reply:
            record["editorial_reply"] = reply
        if references is not None:
            record["wire_output"] = wire_output
        invocation = completion.accept(record)
    else:
        record = journal.output(invocation)
        if (
            record.get("candidate_plan_ref") != candidate_ref
            or record.get("candidate_plan_hash") != candidate_hash
            or record.get("plan_review_ref") != review_ref
        ):
            raise ContractError("planning_output_binding_mismatch")
    return StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        (invocation["input_tokens"] or 0) + prior["input"],
        (invocation["output_tokens"] if invocation["output_tokens"] is not None else profile.output_limit)
        + prior["output"],
    )


def execute_planning(
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    outputs,
    records,
    totals,
    guard,
    references=_LOAD_REFERENCES,
):
    def call(stage, **bindings):
        guard.checkpoint()
        result = execute_planning_stage(
            stage,
            journal=journal,
            gateway=gateway,
            generation=generation,
            command=command,
            manifest=manifest,
            materials=materials,
            references=references,
            totals=totals,
            guard=guard,
            **bindings,
        )
        outputs[stage] = result.output
        records[stage] = result.ref.model_dump(mode="json")
        totals["input"] += result.input_tokens
        totals["output"] += result.output_tokens_or_reservation
        return result.output, records[stage]

    if command.plan_editorial_policy:
        candidate, candidate_ref, review, review_ref = run(call, journal, command, manifest, materials)
    else:
        candidate, candidate_ref, review, review_ref = _original(call, journal, command, manifest, materials)
    proof = record(journal, command, records, candidate, candidate_ref, review, review_ref)
    from podgen.runtime.editorial.plans import capture

    capture(journal, command.run_id, proof)
    return dict(
        plan_mode="own-plan",
        accepted_plan=candidate,
        accepted_plan_ref=candidate_ref,
        accepted_plan_hash=proof["candidate_plan_hash"],
        plan_review=review,
        plan_review_ref=review_ref,
        planning_clearance_ref=clearance_ref(command.run_id).model_dump(mode="json"),
    )


def _original(call, journal, command, manifest, materials):
    if command.planning_parent_run_id is not None:
        from podgen.runtime.editorial.plans import verify

        seed, assessment = verify(journal, command, manifest, materials)
        candidate, review = seed["output"], assessment["output"]
        binding = manifest["planning_continuation"]
        candidate_ref, review_ref = binding["candidate_plan_ref"], binding["plan_review_ref"]
    else:
        candidate, candidate_ref = call("plan")
        if has_blocking_requests(candidate):
            raise RunFailure("planning_needs_research", run_id=command.run_id)
        review, review_ref = call("plan-review", candidate=candidate, candidate_ref=candidate_ref)
    if review["decision"] == "revise" and not has_blocking_requests(review) and command.max_plan_revisions:
        candidate, candidate_ref = call(
            "plan-revise",
            candidate=candidate,
            candidate_ref=candidate_ref,
            review=review,
            review_ref=review_ref,
        )
        if has_blocking_requests(candidate):
            raise RunFailure("planning_needs_research", run_id=command.run_id)
        review, review_ref = call("plan-review-revised", candidate=candidate, candidate_ref=candidate_ref)
    return candidate, candidate_ref, review, review_ref
