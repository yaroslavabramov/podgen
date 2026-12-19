"""Two isolated readings per exact version, bounded rewrites, and an immutable terminal outcome."""

from podgen.domain.canonical import digest

from .contracts import RunFailure
from .episode_editorial_policy import repair_round
from .reading_decision import decide, verify_terminal
from .reading_history import ReviewedScript
from .reading_stage import execute_reading_stage
from .reading_workflow import VERSION, round_ref, round_stage
from .reading_workflow import combine as combine
from .reading_workflow import outcome_ref as outcome_ref
from .script_import import script_content
from .stage import execute_stage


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
    repair_review_references=False,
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
    from .editorial_continuation.source import KEY, offset, seed

    continuing = KEY in manifest

    def rewrite(index, script, script_ref, readings, refs, decision, reviewed=None):
        stage = round_stage("revise", index)
        guard.checkpoint()
        result = execute_reading_stage(
            stage,
            **common,
            script=script,
            script_ref=script_ref,
            readings=readings,
            reading_refs=refs,
            reviewed=reviewed,
            decision=decision,
            approved_plan=own_plan["accepted_plan"] if own_plan else None,
        )
        if result.declined:
            raise RunFailure("terminal_editorial_cut_declined", run_id=command.run_id)
        outputs[stage], records[stage] = result.output, result.ref.model_dump(mode="json")
        totals["input"] += result.input_tokens
        totals["output"] += result.output_tokens_or_reservation
        return result.record, records[stage], result.revision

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
            from .recording_stage import execute_recording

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
            guard.checkpoint()
            stage = round_stage(base, index)
            result = execute_reading_stage(
                stage,
                **common,
                script=script,
                script_ref=script_ref,
                approved_plan=own_plan["accepted_plan"] if origin == "fact" and own_plan else None,
                repair_review_references=repair_review_references,
                active=active,
            )
            reports[origin] = result
            readings[origin], refs[origin] = result.output, result.ref.model_dump(mode="json")
            outputs[stage], records[stage] = result.output, refs[origin]
            totals["input"] += result.input_tokens
            totals["output"] += result.output_tokens_or_reservation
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
                from .editorial_continuation.budget import split_usage

                outcome.update(
                    revisions_completed=offset(manifest) + index,
                    max_total_revisions=manifest[KEY]["max_total_revisions"],
                    usage_ledger=split_usage(manifest, totals),
                )
            from .reading_validation import complete

            verify_terminal(manifest, index, round_record, outcome, script_record, status)
            return complete(journal, command.run_id, manifest, outcome, round_record)
        journal.record(round_record, record_id=ref.record_id)
        reviewed = ReviewedScript(script_ref, script_record, reports)
        script_record, script_ref, active = rewrite(
            index + 1, script, script_ref, readings, refs, decision, reviewed
        )
        script = script_record["output"]
