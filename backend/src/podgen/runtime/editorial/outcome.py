"""Reading decisions, the outcome of the reading rounds and continuation of an exhausted run."""

from contextlib import nullcontext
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
from podgen.runtime.editorial.continuation import (
    KEY,
    assemble,
    inherited_usage,
    load_seed,
    offset,
    terminal_cost_policy,
    verify_assembly,
)
from podgen.runtime.editorial.continuation import VERSION as CONTINUATION_VERSION
from podgen.runtime.editorial.contracts import WritingRunCommand, command_payload, run_manifest_ref
from podgen.runtime.editorial.plans import clearance_ref, verify_clearance
from podgen.runtime.editorial.workflow import (
    combine,
    may_rewrite,
    outcome_ref,
    round_ref,
)
from podgen.runtime.requests.compiler import materials_hash
from podgen.writing.duration_views import shortfall
from podgen.writing.revision import terminal_cut


def read_outcome(journal, run_id):

    descriptor = read_descriptor(journal, run_id)
    return descriptor.outcome if descriptor else None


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


MAX_REVISIONS = 3


MAX_WITH_TERMINAL_CUT = MAX_REVISIONS + 1


def continuation_id(parent, *, final_cut=False):
    return uuid5(parent, terminal_cut.VERSION if final_cut else CONTINUATION_VERSION)


def _source(journal, parent, *, final_cut=False):
    manifest = journal.manifest(parent)
    command = WritingRunCommand.model_validate(manifest["command"])
    if command.episode_editorial_policy is not None:
        raise ContractError("episode_editorial_continuation_not_available")
    outcome = read_outcome(journal, parent)
    if outcome is None or outcome["status"] != "revision_limit_exhausted":
        raise ContractError("editorial_continuation_requires_exhausted_run")
    consumed = offset(manifest) + command.max_script_revisions
    if final_cut:
        if consumed != MAX_REVISIONS or manifest.get(KEY, {}).get("contract") != CONTINUATION_VERSION:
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
        proof = verify_clearance(journal, parent)
        plan = dict(
            clearance_ref=clearance_ref(parent).model_dump(mode="json"),
            candidate_ref=proof["candidate_plan_ref"],
            candidate_hash=proof["candidate_plan_hash"],
            review_ref=proof["plan_review_ref"],
        )
    if plan is not None:
        proof_record = journal.read(RuntimeRef.model_validate(plan["clearance_ref"]))
        proof = verify_clearance(journal, UUID(proof_record["run_id"]))
        if (proof["candidate_plan_ref"], proof["candidate_plan_hash"], proof["plan_review_ref"]) != (
            plan["candidate_ref"],
            plan["candidate_hash"],
            plan["review_ref"],
        ):
            raise ContractError("editorial_continuation_plan_changed")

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

    return load_seed(journal, manifest, read_outcome)
