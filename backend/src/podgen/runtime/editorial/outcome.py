"""Reading decisions and the immutable outcome of the reading rounds, with their replay."""

from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass
from uuid import UUID, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one
from podgen.persistence.read_authorization import read_connection
from podgen.persistence.runtime_publication import append_evaluation_batch
from podgen.runtime.editorial.budgets import effective_ceiling
from podgen.runtime.editorial.continuation import KEY, assemble, offset
from podgen.runtime.editorial.continuation import VERSION as CONTINUATION_VERSION
from podgen.runtime.editorial.contracts import WritingRunCommand, command_payload, run_manifest_ref
from podgen.runtime.editorial.workflow import VERSION as REVIEW_WORKFLOW
from podgen.runtime.editorial.workflow import (
    combine,
    may_rewrite,
    outcome_ref,
    repair_round,
    round_ref,
    round_stage,
)
from podgen.runtime.requests.compiler import materials_hash
from podgen.writing import prompt_cache
from podgen.writing.duration_views import shortfall
from podgen.writing.reading_audit.scopes import select_mode
from podgen.writing.revision import terminal_cut
from podgen.writing.revision.apply import materialize
from podgen.writing.revision.assignment import required_readings
from podgen.writing.revision.context import DIALOGUE_VERSION
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest
from podgen.writing.revision.contracts import VERSION as REVISION_VERSION
from podgen.writing.revision.contracts import SequenceRevision, StructuralRevision, TargetedRevision
from podgen.writing.revision.replies import offer_replies
from podgen.writing.revision.sequences import sequence_catalog
from podgen.writing.revision.targets import model_targets, target_catalog
from podgen.writing.story_views import editorial_frame


def read_outcome(journal, run_id):

    descriptor = read_descriptor(journal, run_id)
    return descriptor.outcome if descriptor else None


def audit_outcome(journal, run_id):
    """Explicit full replay, independent of a previously persisted validation."""
    replay = replay_outcome

    checked = replay(journal, run_id, read_outcome)
    return checked.outcome if checked is not None else None


def outcome_result(outcome, command):
    kept = outcome["status"] == "keep"
    result = dict(
        run_id=str(command.run_id),
        case_id=command.case_id,
        status="completed_unaccepted" if kept else "needs_attention",
        review_status=outcome["status"],
        failure_code=None if kept else "independent_review_" + outcome["status"],
        output_refs=outcome["output_refs"],
        final_script_ref=outcome["script_ref"],
        outcome_ref=outcome_ref(command.run_id).model_dump(mode="json"),
        token_usage_or_reservation=outcome["token_usage_or_reservation"],
        semantic_acceptance=False,
        production_ready=False,
    )
    result.update(
        {
            key: outcome[key]
            for key in ("revisions_completed", "max_total_revisions", "usage_ledger")
            if key in outcome
        }
    )
    return result


@dataclass(frozen=True)
class ValidatedOutcome:
    run_id: UUID
    outcome: dict
    output_language: str


def complete(journal, run_id, manifest, outcome, terminal_round):
    """The reading cycle has checked both reviews against the chosen script."""
    records = [
        (round_ref(run_id, terminal_round["index"]), terminal_round, True),
        (outcome_ref(run_id), outcome, True),
    ]
    archive_write(
        journal.repo,
        journal.project,
        lambda tx: append_evaluation_batch(journal.repo, tx, journal.project, records),
    )
    return ValidatedOutcome(run_id, outcome, manifest.get("output_language", "ru"))


def read_descriptor(journal, run_id, *, outcome=None):
    """Read the final result and its language without opening the provider archive."""
    ref = outcome_ref(run_id)
    manifest = run_manifest_ref(run_id)
    with read_connection(journal.repo) as tx:
        journal.authorize(tx)
        row = one(
            tx,
            """SELECT w.actor_id,w.manifest_id,r.record_id FROM evaluation_writing_runs w
             LEFT JOIN runtime_records r ON r.project_id=w.project_id AND r.record_id=:record
             WHERE w.project_id=:project AND w.run_id=:run""",
            project=journal.project,
            run=run_id,
            record=ref.record_id,
        )
        if not row:
            return None
        if row["actor_id"] != journal.repo.actor_id or row["manifest_id"] != manifest.record_id:
            raise AccessDenied()
        if not row["record_id"]:
            return None
        if outcome is None:
            outcome, settings = journal.repo.get_runtime_many(journal.project, [ref, manifest])
        else:
            settings = journal.repo.get_runtime(journal.project, manifest)
    if outcome.get("contract") != "independent-reading-outcome/1" or outcome.get("run_id") != str(run_id):
        raise Conflict("invalid_independent_outcome")
    return ValidatedOutcome(run_id, outcome, settings.get("output_language", "ru"))


@dataclass(frozen=True)
class AuditedRecords:
    """The five immutable records checked by a live review or an archive audit."""

    outcome: dict
    manifest_ref: RuntimeRef
    manifest: dict
    script: dict
    reader: dict
    fact: dict


def decide(manifest, index, readings, script):
    command = manifest["command"]
    gap = shortfall(manifest.get("solo_word_budget"), script)
    ordinary = index < command["max_script_revisions"]
    decision = combine(readings, shortfall=gap if ordinary else None)
    status = decision["recommendation"]
    if status == "revise":
        # The extra pass is strictly local. It cannot take a whole-script brief.
        allowed = may_rewrite(command, index, readings, short=bool(gap))
        status = None if allowed else "revision_limit_exhausted"
    elif gap and status == "keep":
        # Both readings passed. Only the user can now release this script to audio.
        decision["shortfall"] = gap
    return decision, status


def verify_terminal(manifest, index, record, outcome, script, expected_status):
    from podgen.runtime.editorial.continuation import KEY, offset

    if expected_status is None:
        raise Conflict("independent_round_limit_mismatch")
    if (
        outcome["status"] != expected_status
        or outcome.get("shortfall") != record["decision"].get("shortfall")
        or outcome["script_ref"] != record["script_ref"]
        or outcome["script_hash"] != digest(script["output"])
        or outcome["output"] != script["output"]
        or outcome["reading_refs"] != record["reading_refs"]
    ):
        raise Conflict("independent_final_script_mismatch")
    if KEY in manifest:
        from podgen.runtime.editorial.continuation import split_usage

        if (
            outcome.get("revisions_completed") != offset(manifest) + index
            or outcome.get("max_total_revisions") != manifest[KEY]["max_total_revisions"]
            or outcome.get("usage_ledger") != split_usage(manifest, outcome["token_usage_or_reservation"])
        ):
            raise Conflict("editorial_continuation_outcome_mismatch")


def verify_rewrite(journal, run_id, index, previous, script, readings, reading_refs, manifest):
    from podgen.runtime.editorial.continuation import offset

    rewrite = journal.invocation(run_id, round_stage("revise", index))
    decision, status = decide(manifest, index - 1, readings, script)
    if status is not None or not rewrite or rewrite["status"] != "completed":
        raise Conflict("independent_round_rewrite_missing")
    rewritten = journal.output(rewrite)
    if rewritten["script_ref"] != previous or rewritten["reading_refs"] != reading_refs:
        raise Conflict("independent_round_rewrite_mismatch")
    if enabled(manifest):
        from podgen.writing.revision.context import from_manifest as revision_context_from_manifest

        verify_record(
            rewritten,
            script=script,
            composition=source_state(journal, previous, script),
            readings=readings,
            speakers={row["speaker"] for row in script["utterances"]},
            version=offset(manifest) + index - 1,
            shortfall=decision.get("shortfall"),
            revision_context_contract=revision_context_from_manifest(manifest),
            final_cut=manifest["command"].get("editorial_terminal_cut", False),
            unresolved_questions=journal.read(
                RuntimeRef(record_kind="tool_execution", record_id=rewrite["request_record_id"])
            )["context"]["unresolved_questions"],
        )
        if rewritten["revision"]["application"].get("decline_reason") is not None:
            raise Conflict("terminal_cut_decline_cannot_publish_outcome")
    return RuntimeRef(record_kind="tool_execution", record_id=rewrite["output_record_id"]).model_dump(
        mode="json"
    )


def supports(command):
    return getattr(command, "writing_strategy", "whole_episode") == "whole_episode"


def enabled(manifest):
    value = manifest.get("script_revision_contract")
    if value is None:
        return False
    if value != REVISION_VERSION:
        raise ContractError("unknown_script_revision_contract")
    return True


def schemas(*, prompt_cache_layout=None):
    prompt_cache.validate(prompt_cache_layout)
    result = {
        "targeted": TargetedRevision.model_json_schema(),
        "sequence": SequenceRevision.model_json_schema(),
        "structural": StructuralRevision.model_json_schema(),
    }
    if prompt_cache_layout is not None:
        for mode in ("targeted", "sequence"):
            definitions = result[mode]["$defs"]
            for model, pattern in (
                ("ReplaceText", r"^T[1-9][0-9]*$"),
                ("DeleteText", r"^T[1-9][0-9]*$"),
                ("InsertUtterances", r"^B[0-9]+$"),
            ):
                definitions[model]["properties"]["target_id"]["pattern"] = pattern
            if mode == "sequence":
                definitions["SequenceEdit"]["properties"]["range_id"]["pattern"] = r"^R[1-9][0-9]*$"
    return result


def validate_manifest(manifest):
    if enabled(manifest) and manifest.get("revision_response_schemas") != schemas(
        prompt_cache_layout=prompt_cache.from_manifest(manifest)
    ):
        raise Conflict("revision_output_contract_changed")


def operation(script, readings, version, *, revision_context_contract=None, final_cut=False, shortfall=None):
    try:
        if final_cut:
            return dict(
                mode="targeted",
                script_version=version,
                targets=[terminal_cut.offered_target(script, readings)],
                sequences=[],
                terminal_cut=terminal_cut.VERSION,
            )
        if shortfall:
            return dict(
                mode="structural", script_version=version, targets=[], sequences=[], shortfall=shortfall
            )
        readings = required_readings(readings)
        mode = select_mode(readings)
        sequences = sequence_catalog(script, readings) if mode == "sequence" else []
        targets = []
        if mode != "structural":
            targets = target_catalog(script, readings, require_targets=mode == "targeted", required_only=True)
            if revision_context_contract == DIALOGUE_VERSION:
                offer_replies(script, targets, sequences)
        return dict(mode=mode, script_version=version, targets=targets, sequences=sequences)
    except (ValueError, KeyError) as error:
        raise ContractError(str(error)) from None


def bound_schema(manifest, selection):
    if "terminal_cut" in selection:
        return deepcopy(manifest[terminal_cut.SCHEMA_KEY])
    result = deepcopy(manifest["revision_response_schemas"][selection["mode"]])
    if prompt_cache.from_manifest(manifest) is not None:
        return result
    if selection["mode"] != "structural":
        if not selection["targets"]:
            result["properties"]["edits"]["maxItems"] = 0
        for model, kind in (
            ("ReplaceText", "text"),
            ("DeleteText", "text"),
            ("InsertUtterances", "boundary"),
        ):
            ids = [row["target_id"] for row in selection["targets"] if row["kind"] == kind]
            if ids:
                result["$defs"][model]["properties"]["target_id"]["enum"] = ids
        if selection["mode"] == "sequence":
            result["$defs"]["SequenceEdit"]["properties"]["range_id"]["enum"] = [
                row["range_id"] for row in selection["sequences"]
            ]
    return result


def model_operation(selection):
    view = dict(
        mode=selection["mode"],
        script_version=selection["script_version"],
        targets=model_targets(selection["targets"]),
        sequences=[
            dict(
                range_id=row["range_id"],
                first_utterance_index=row["start"],
                last_utterance_index=row["end"] - 1,
            )
            for row in selection["sequences"]
        ],
    )
    if "shortfall" in selection:
        view["shortfall"] = deepcopy(selection["shortfall"])
    if "terminal_cut" in selection:
        view["constraint"] = (
            "Read the offered passage with the surviving script. Return one delete of the only target "
            "if cutting it alone resolves the assignment without loss of necessary meaning. "
            "If it does not, return no edits and explain why in decline_reason."
        )
    return view


def output_model(selection):
    if "terminal_cut" in selection:
        return terminal_cut.TerminalCutRevision
    return {"targeted": TargetedRevision, "sequence": SequenceRevision, "structural": StructuralRevision}[
        selection["mode"]
    ]


def apply(selection, wire, *, script, composition, speakers, expected_hash, unresolved_questions=None):
    payload = wire
    if "terminal_cut" in selection:
        decision = terminal_cut.TerminalCutRevision.model_validate(wire)
        if decision.decline_reason is not None:
            if digest(script) != expected_hash:
                raise ValueError("revision_source_version_mismatch")
            return (
                script,
                composition,
                dict(
                    contract=REVISION_VERSION,
                    operation=deepcopy(selection),
                    wire_output=deepcopy(wire),
                    application=dict(base_script_hash=expected_hash, decline_reason=decision.decline_reason),
                ),
            )
        payload = decision.model_dump(mode="json", exclude={"decline_reason"})
    output, state, proof = materialize(
        selection["mode"],
        payload,
        script=script,
        catalog=selection["targets"],
        speakers=speakers,
        composition=composition,
        expected_hash=expected_hash,
        sequence_catalog=selection["sequences"],
    )
    if state is not None:
        questions = (
            unresolved_questions
            if unresolved_questions is not None
            else (composition or {}).get("unresolved_questions", [])
        )
        state["unresolved_questions"] = deepcopy(list(questions))
    record = dict(
        contract=REVISION_VERSION,
        operation=deepcopy(selection),
        wire_output=deepcopy(wire),
        application=proof,
    )
    return output, state, record


def verify_record(
    record,
    *,
    script,
    composition,
    readings,
    speakers,
    version,
    unresolved_questions=None,
    revision_context_contract=None,
    final_cut=False,
    shortfall=None,
):
    revision = record["revision"]
    selection = operation(
        script,
        readings,
        version,
        revision_context_contract=revision_context_contract,
        final_cut=final_cut,
        shortfall=shortfall,
    )
    output, state, replay = apply(
        selection,
        revision["wire_output"],
        script=script,
        composition=composition,
        speakers=speakers,
        expected_hash=digest(script),
        unresolved_questions=unresolved_questions,
    )
    if revision != replay or record["output"] != output or record["composition"] != state:
        raise Conflict("revision_application_mismatch")


MAX_REVISIONS = 3
MAX_WITH_TERMINAL_CUT = MAX_REVISIONS + 1


def continuation_id(parent, *, final_cut=False):
    return uuid5(parent, terminal_cut.VERSION if final_cut else CONTINUATION_VERSION)


def _source(journal, parent, *, final_cut=False):
    manifest = journal.manifest(parent)
    command = WritingRunCommand.model_validate(manifest["command"])
    if command.episode_editorial_policy is not None:
        raise ContractError("episode_editorial_continuation_not_available")
    if (
        command.input_contract != "editorial-role-packets/1"
        or command.review_mode != "independent-readings/1"
    ):
        raise ContractError("editorial_continuation_requires_independent_readings")
    outcome = read_outcome(journal, parent)
    if outcome is None or outcome["status"] != "revision_limit_exhausted":
        raise ContractError("editorial_continuation_requires_exhausted_run")
    consumed = offset(manifest) + command.max_script_revisions
    if final_cut:
        if (
            consumed != MAX_REVISIONS
            or manifest.get(KEY, {}).get("contract") != CONTINUATION_VERSION
            or not manifest.get("script_revision_contract")
        ):
            raise ContractError("terminal_cut_requires_exhausted_third_revision")
        refs = outcome["reading_refs"]
        reader, fact = journal.read_many(
            [RuntimeRef.model_validate(refs[role]) for role in ("reader", "fact")]
        )
        try:
            terminal_cut.offered_target(outcome["output"], dict(reader=reader["output"], fact=fact["output"]))
        except ContractError:
            raise
        except ValueError as error:
            raise ContractError(str(error)) from None
    elif consumed >= MAX_REVISIONS:
        raise ContractError("editorial_continuation_revision_limit_exhausted")
    if command.max_script_revisions < 1:
        raise ContractError("editorial_continuation_revision_resources_missing")
    return manifest, command, outcome, consumed


def _admission_source(journal, parent, final_cut):
    from podgen.runtime.editorial.continuation import terminal_cost_policy

    with journal.read_operation() if final_cut else nullcontext():
        manifest, command, outcome, consumed = _source(journal, parent, final_cut=final_cut)
        ceiling = effective_ceiling(journal, parent)
        budget = terminal_cost_policy(journal, parent, manifest) if final_cut else None
    return manifest, command, outcome, consumed, ceiling, budget


def _command(source, parent, ceiling, additional_input, additional_output, *, final_cut=False):
    values = source.model_dump(mode="json")
    values.update(
        run_id=str(continuation_id(parent, final_cut=final_cut)),
        editorial_parent_run_id=str(parent),
        editorial_additional_input_tokens=additional_input,
        editorial_additional_output_tokens=additional_output,
        editorial_terminal_cut=final_cut,
        max_script_revisions=1,
        initial_script_ref=None,
        recording=None,  # the continuation revises the saved recording; it never records again
        planning_parent_run_id=None,
        planning_continuation_limit=None,
        limits=dict(
            source.limits.model_dump(mode="json"),
            max_total_input_tokens=ceiling + additional_input,
            max_total_output_tokens=source.limits.max_total_output_tokens + additional_output,
        ),
    )
    return WritingRunCommand.model_validate(values)


def build_command(journal, parent, *, additional_input, additional_output=0, run_id=None, final_cut=False):
    if any(type(value) is not int or value < 0 for value in (additional_input, additional_output)):
        raise ContractError("editorial_continuation_invalid_allowance")
    if run_id is not None and run_id != continuation_id(parent, final_cut=final_cut):
        raise ContractError("editorial_continuation_run_id_mismatch")
    _, source, _, _, ceiling, _ = _admission_source(journal, parent, final_cut)
    result = _command(
        source,
        parent,
        ceiling,
        additional_input,
        additional_output,
        final_cut=final_cut,
    )
    if journal.run(result.run_id) is not None and journal.manifest(result.run_id)[
        "command"
    ] != command_payload(result):
        raise ContractError("editorial_continuation_allowance_changed")
    return result


def source_binding(journal, command, materials):
    parent = command.editorial_parent_run_id
    final_cut = command.editorial_terminal_cut
    manifest, source, outcome, consumed, ceiling, budget = _admission_source(journal, parent, final_cut)
    expected = _command(
        source,
        parent,
        ceiling,
        command.editorial_additional_input_tokens,
        command.editorial_additional_output_tokens,
        final_cut=final_cut,
    )
    if command != expected:
        raise ContractError("editorial_continuation_command_mismatch")
    if manifest["materials_hash"] != materials_hash(materials.as_payload()):
        raise ContractError("editorial_continuation_materials_changed")
    prior = manifest.get(KEY)
    plan = prior.get("accepted_plan") if prior else None
    if command.plan_mode == "own-plan" and plan is None:
        from podgen.runtime.editorial.plans import clearance_ref, verify_clearance

        proof = verify_clearance(journal, parent)
        plan = dict(
            clearance_ref=clearance_ref(parent).model_dump(mode="json"),
            candidate_ref=proof["candidate_plan_ref"],
            candidate_hash=proof["candidate_plan_hash"],
            review_ref=proof["plan_review_ref"],
        )
    if plan is not None:
        from podgen.runtime.editorial.plans import verify_clearance

        proof_record = journal.read(RuntimeRef.model_validate(plan["clearance_ref"]))
        proof = verify_clearance(journal, UUID(proof_record["run_id"]))
        if (proof["candidate_plan_ref"], proof["candidate_plan_hash"], proof["plan_review_ref"]) != (
            plan["candidate_ref"],
            plan["candidate_hash"],
            plan["review_ref"],
        ):
            raise ContractError("editorial_continuation_plan_changed")
    from podgen.runtime.editorial.continuation import inherited_usage
    from podgen.runtime.editorial.workflow import outcome_ref

    usage, planning_usage = inherited_usage(journal, manifest, outcome)
    if (
        usage["input"] > command.limits.max_total_input_tokens
        or usage["output"] > command.limits.max_total_output_tokens
    ):
        raise ContractError("editorial_continuation_budget_insufficient")

    binding = dict(
        contract=terminal_cut.VERSION if final_cut else CONTINUATION_VERSION,
        parent_run_id=str(parent),
        root_run_id=prior["root_run_id"] if prior else str(parent),
        parent_manifest_hash=digest(manifest),
        outcome_ref=outcome_ref(parent).model_dump(mode="json"),
        outcome_hash=digest(outcome),
        script_ref=outcome["script_ref"],
        script_hash=outcome["script_hash"],
        reading_refs=outcome["reading_refs"],
        accepted_plan=plan,
        materials_hash=manifest["materials_hash"],
        revisions_completed_before=consumed,
        max_total_revisions=MAX_WITH_TERMINAL_CUT if final_cut else MAX_REVISIONS,
        inherited_usage=usage,
        planning_ancestry_usage=planning_usage,
        parent_input_ceiling=ceiling,
        parent_output_ceiling=source.limits.max_total_output_tokens,
        additional_input_tokens=command.editorial_additional_input_tokens,
        additional_output_tokens=command.editorial_additional_output_tokens,
        elapsed_policy="per-admitted-run/1",
    )
    if final_cut:
        binding["terminal_cut_cost_budget"] = budget
    return binding, manifest, outcome


def verify(journal, command, manifest, materials):
    binding, parent, outcome = source_binding(journal, command, materials)
    if manifest.get(KEY) != binding:
        raise ContractError("editorial_continuation_binding_changed")
    from podgen.runtime.editorial.continuation import verify_assembly

    verify_assembly(command, parent, binding, manifest)
    return outcome


def own_plan(journal, manifest):
    plan = manifest[KEY]["accepted_plan"]
    if plan is None:
        return None
    return dict(
        accepted_plan=journal.read(RuntimeRef.model_validate(plan["candidate_ref"]))["output"],
        accepted_plan_ref=plan["candidate_ref"],
        planning_clearance_ref=plan["clearance_ref"],
        plan_review_ref=plan["review_ref"],
        accepted_plan_hash=plan["candidate_hash"],
    )


def create(command, journal, materials):
    binding, parent, _ = source_binding(journal, command, materials)
    return journal.create_run(command, assemble(command, parent, binding))


def seed(journal, manifest):
    from podgen.runtime.editorial.continuation import load_seed

    return load_seed(journal, manifest, read_outcome)


def _load_round(journal, run_id, index, round_ref, previous):
    """Read the expected script and both commissions from the same attempt lineage."""
    roles = {"reader": round_stage("reader-review", index), "fact": round_stage("fact-review", index)}
    with journal.read_operation():
        attempts = journal.attempts_many(run_id, roles.values())
        refs = {"round": RuntimeRef.model_validate(round_ref), "script": RuntimeRef.model_validate(previous)}
        for role, stage in roles.items():
            if not attempts[stage] or attempts[stage][-1]["status"] != "completed":
                raise Conflict("independent_round_reading_missing")
            invocation = attempts[stage][-1]
            for field in ("output", "request"):
                refs[role, field] = RuntimeRef(
                    record_kind="tool_execution", record_id=invocation[f"{field}_record_id"]
                )
        payloads = dict(zip(refs, journal.read_many(refs.values()), strict=True))
    record, script = payloads["round"], payloads["script"]
    commissions = []
    for role, stage in roles.items():
        if record["reading_refs"][role] != refs[role, "output"].model_dump(mode="json"):
            raise Conflict("independent_round_reading_mismatch")
        commissions.append(
            (role, stage, attempts[stage][-1], payloads[role, "output"], payloads[role, "request"])
        )
    return record, script, commissions


def replay_outcome(journal, run_id, read_parent):
    ref = outcome_ref(run_id)
    with journal.read_operation():
        with read_connection(journal.repo) as tx:
            journal.authorize(tx)
            if not one(
                tx,
                "SELECT record_id FROM runtime_records WHERE project_id=:p AND record_id=:r",
                p=journal.project,
                r=ref.record_id,
            ):
                return None
        manifest_ref = RuntimeRef(
            record_kind="context_assembly", record_id=journal.run(run_id)["manifest_id"]
        )
        outcome, manifest = journal.read_many([ref, manifest_ref])
    if (
        outcome.get("contract") != "independent-reading-outcome/1"
        or outcome.get("review_workflow") != REVIEW_WORKFLOW
        or manifest.get("review_workflow") != REVIEW_WORKFLOW
        or outcome.get("run_id") != str(run_id)
    ):
        raise Conflict("invalid_independent_outcome")
    from podgen.runtime.editorial.continuation import KEY, load_seed, offset

    audit_materials = None
    if manifest.get("reading_audit_contract") is not None:
        from podgen.runtime.editorial.reading_audit.replay import load_materials

        audit_materials = load_materials(journal, manifest)

    start = 1 if KEY in manifest else 0
    ordinary_limit = manifest["command"]["max_script_revisions"]
    repair = repair_round(manifest["command"])
    last = start + len(outcome["rounds"]) - 1
    if not outcome["rounds"] or last > (repair or ordinary_limit):
        raise Conflict("independent_round_limit_mismatch")
    previous = manifest["command"].get("initial_script_ref") or outcome["output_refs"]["draft"]
    if start:
        original, previous, readings, refs = load_seed(journal, manifest, read_parent)
        previous = verify_rewrite(journal, run_id, 1, previous, original, readings, refs, manifest)
    # The revision policy bounds this audit. Adjacent rounds share the same
    # immutable script, writer and two reports. Remote reads release all grants
    # before waiting, and publication authorizes the final binding separately.
    with journal.read_operation():
        for index, round_ref in enumerate(outcome["rounds"], start=start):
            record, script_record, commissions = _load_round(journal, run_id, index, round_ref, previous)
            script = script_record["output"]
            script_hash = digest(script)
            if (
                record["run_id"] != str(run_id)
                or record["index"] != index
                or record["script_ref"] != previous
                or record["script_hash"] != script_hash
                or start
                and record.get("global_revision_index") != offset(manifest) + index
            ):
                raise Conflict("independent_round_script_mismatch")
            readings = {}
            for origin, stage, invocation, output, request in commissions:
                if (
                    output["script_ref"] != previous
                    or output["script_hash"] != script_hash
                    or request["context"]["script_ref"] != previous
                    or request["context"]["script_hash"] != script_hash
                ):
                    raise Conflict("independent_round_reading_mismatch")
                if manifest.get("reading_audit_contract") is not None:
                    from podgen.runtime.editorial.reading_audit.replay import verify_outcome_reading

                    verify_outcome_reading(
                        journal,
                        run_id,
                        stage,
                        manifest,
                        script,
                        previous,
                        invocation,
                        request["context"],
                        output,
                        audit_materials,
                    )
                readings[origin] = output["output"]
            decision, status = decide(manifest, index, readings, script)
            if record["decision"] != decision:
                raise Conflict("independent_round_decision_mismatch")
            if index < last:
                if status is not None:
                    raise Conflict("independent_round_limit_mismatch")
                previous = verify_rewrite(
                    journal, run_id, index + 1, previous, script, readings, record["reading_refs"], manifest
                )
    verify_terminal(manifest, index, record, outcome, script_record, status)
    reports = {role: output for role, _, _, output, _ in commissions}
    return AuditedRecords(outcome, manifest_ref, manifest, script_record, reports["reader"], reports["fact"])


def source_state(journal, ref, script):
    return _composition(journal, journal.read(RuntimeRef.model_validate(ref)), script)


def _composition(journal, record, script):
    visited = set()
    while True:
        if record.get("output") != script:
            raise Conflict("revision_source_version_mismatch")
        if "composition" in record:
            return record["composition"]
        if record.get("contract") != "independent-reading-outcome/1":
            return None
        target = RuntimeRef.model_validate(record["script_ref"])
        if target.record_id in visited:
            raise Conflict("revision_source_cycle")
        visited.add(target.record_id)
        record = journal.read(target)


@dataclass(frozen=True)
class RevisionInvocation:
    selection: dict
    schema: dict
    script: dict
    composition: dict | None
    speakers: tuple
    unresolved_questions: list

    @property
    def model(self):
        return output_model(self.selection)

    @property
    def context(self):
        return dict(
            revision_contract=REVISION_VERSION,
            revision_operation_hash=digest(self.selection),
            revision_operation=deepcopy(self.selection),
            revision_schema_hash=digest(self.schema),
            composition_hash=digest(self.composition),
            unresolved_questions=deepcopy(self.unresolved_questions),
        )

    @property
    def inputs(self):
        return dict(revision_operation=model_operation(self.selection), composition=self.composition)

    def apply(self, wire):
        return apply(
            self.selection,
            wire,
            script=self.script,
            composition=self.composition,
            speakers=self.speakers,
            expected_hash=digest(self.script),
            unresolved_questions=self.unresolved_questions,
        )

    def verify(self, record):
        output, state, proof = self.apply(record["revision"]["wire_output"])
        if record["output"] != output or record["composition"] != state or record["revision"] != proof:
            raise Conflict("revision_application_mismatch")


def prepare(
    journal,
    stage,
    manifest,
    *,
    script,
    script_ref,
    readings,
    reading_refs,
    speakers,
    approved_plan,
    reviewed=None,
    shortfall=None,
):
    if not stage.startswith("revise-") or not enabled(manifest):
        return None
    if set(readings or {}) != {"reader", "fact"} or set(reading_refs or {}) != {"reader", "fact"}:
        raise Conflict("revision_readings_missing")
    if reviewed is None:
        source, *reports = journal.read_many(
            [RuntimeRef.model_validate(ref) for ref in (script_ref, *reading_refs.values())]
        )
    else:
        source, reports = reviewed.records(script_ref, reading_refs)
    composition = _composition(journal, source, script)
    questions = (composition or {}).get("unresolved_questions")
    if questions is None:
        questions = (
            editorial_frame(approved_plan, projection_version=manifest["role_projection_version"])[
                "unresolved_questions"
            ]
            if approved_plan
            else []
        )
    for origin, record in zip(reading_refs, reports, strict=True):
        if (
            record["output"] != readings[origin]
            or record["script_ref"] != script_ref
            or record["script_hash"] != digest(script)
        ):
            raise Conflict("revision_readings_binding_mismatch")
    from podgen.runtime.editorial.continuation import offset

    selection = operation(
        script,
        readings,
        int(stage.rsplit("-", 1)[1]) - 1 + offset(manifest),
        revision_context_contract=revision_context_from_manifest(manifest),
        shortfall=shortfall,
        final_cut=manifest["command"].get("editorial_terminal_cut", False),
    )
    return RevisionInvocation(
        selection,
        bound_schema(manifest, selection),
        script,
        composition,
        tuple(speakers),
        questions,
    )
