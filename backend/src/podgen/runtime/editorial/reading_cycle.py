"""Run the episode readings and hand a complete revision to both reviewers."""

from podgen.domain.canonical import digest
from podgen.runtime.editorial.continuation import split_usage
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.drafting import ReviewedScript, execute_stage, script_content
from podgen.runtime.editorial.outcome import KEY, complete, decide, offset, seed
from podgen.runtime.editorial.reading import execute_reading_stage
from podgen.runtime.editorial.recording import execute_recording
from podgen.runtime.editorial.workflow import VERSION, repair_round, round_ref, round_stage
from podgen.writing.duration_views import shortfall
from podgen.writing.model_policy import EXPANSIONS


def execute_reading_cycle(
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
    own_plan,
):
    common = dict(
        journal=journal,
        gateway=gateway,
        generation=generation,
        command=command,
        manifest=manifest,
        materials=materials,
        totals=totals,
        guard=guard,
    )

    continuing = KEY in manifest

    def run_stage(stage, **inputs):
        guard.checkpoint()
        result = execute_reading_stage(stage, **common, **inputs)
        if result.declined:
            raise RunFailure("terminal_editorial_cut_declined", run_id=command.run_id)
        outputs[stage], records[stage] = result.output, result.ref.model_dump(mode="json")
        totals["input"] += result.input_tokens
        totals["output"] += result.output_tokens_or_reservation
        return result

    def rewrite(index, script, script_ref, readings, refs, decision, reviewed=None):
        stage = round_stage("revise", index)
        assignment = dict(
            readings=readings,
            reading_refs=refs,
            approved_plan=own_plan["accepted_plan"] if own_plan else None,
        )
        result = run_stage(
            stage, script=script, script_ref=script_ref, reviewed=reviewed, decision=decision, **assignment
        )
        # A script short on entry already went through the repair/expand handoff.
        # Only ordinary passes can commission new material, once per pass.
        followup = EXPANSIONS.get(stage)
        if (
            followup in manifest["stages"]
            and not decision.get("shortfall")
            and (gap := shortfall(manifest["solo_word_budget"], result.output))
        ):
            result = run_stage(
                followup,
                script=result.output,
                script_ref=records[stage],
                active=result.revision,
                decision=dict(recommendation="revise", reason="solo_script_too_short", shortfall=gap),
                **assignment,
            )
        return result.record, result.ref.model_dump(mode="json"), result.revision

    active = None
    if continuing:
        totals.update(manifest[KEY]["inherited_usage"])
        script, script_ref, readings, refs = seed(journal, manifest)
        outputs["draft"], records["draft"] = script, script_ref
        decision, _ = decide(manifest, 0, readings, script)
        script_record, script_ref, active = rewrite(1, script, script_ref, readings, refs, decision)
        script = script_record["output"]
    elif command.initial_script_ref is not None:
        script_record = journal.repo.get_runtime(command.project_id, command.initial_script_ref)
        script = script_content(script_record, materials.speaker_labels)
        script_ref = command.initial_script_ref.model_dump(mode="json")
        if digest(script) != manifest["initial_script_hash"]:
            raise RunFailure("initial_script_changed", run_id=command.run_id)
        outputs["draft"], records["draft"] = script, script_ref
    else:
        if command.recording is not None:
            initial = execute_recording(**common, own_plan=own_plan)
        else:
            initial = execute_stage("draft", **common, outputs=outputs, records=records, own_plan=own_plan)
        script_record = initial.record
        script, script_ref = initial.output, initial.ref.model_dump(mode="json")
        outputs["draft"], records["draft"] = script, script_ref
        totals["input"] += initial.input_tokens
        totals["output"] += initial.output_tokens_or_reservation
    rounds = []
    repair = repair_round(manifest["command"])
    for index in range(1 if continuing else 0, (repair or command.max_script_revisions) + 1):
        readings, refs, reports = {}, {}, {}
        for origin, base in (("reader", "reader-review"), ("fact", "fact-review")):
            stage = round_stage(base, index)
            result = run_stage(
                stage,
                script=script,
                script_ref=script_ref,
                approved_plan=own_plan["accepted_plan"] if origin == "fact" and own_plan else None,
                active=active,
            )
            reports[origin] = result
            readings[origin], refs[origin] = result.output, records[stage]
        decision, status = decide(manifest, index, readings, script)
        round_record = dict(
            contract="independent-reading-round/1",
            review_workflow=VERSION,
            run_id=str(command.run_id),
            index=index,
            script_ref=script_ref,
            script_hash=digest(script),
            reading_refs=refs,
            decision=decision,
        )
        if continuing:
            round_record["global_revision_index"] = offset(manifest) + index
        ref = round_ref(command.run_id, index)
        rounds.append(ref.model_dump(mode="json"))
        if status is not None:
            outcome = dict(
                contract="independent-reading-outcome/1",
                review_workflow=VERSION,
                run_id=str(command.run_id),
                status=status,
                script_ref=script_ref,
                script_hash=digest(script),
                reading_refs=refs,
                rounds=rounds,
                output_refs=dict(records),
                token_usage_or_reservation=dict(totals),
                output=script,
                semantic_acceptance=False,
                production_ready=False,
            )
            if gap := decision.get("shortfall"):
                outcome["shortfall"] = gap
            if continuing:
                outcome.update(
                    revisions_completed=offset(manifest) + index,
                    max_total_revisions=manifest[KEY]["max_total_revisions"],
                    usage_ledger=split_usage(manifest, totals),
                )

            return complete(journal, command.run_id, manifest, outcome, round_record)
        journal.record(round_record, record_id=ref.record_id)
        reviewed = ReviewedScript(script_ref, script_record, reports)
        script_record, script_ref, active = rewrite(
            index + 1, script, script_ref, readings, refs, decision, reviewed
        )
        script = script_record["output"]
