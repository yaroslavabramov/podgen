"""Reading decisions and the outcome of the reading rounds."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one
from podgen.persistence.read_authorization import read_connection
from podgen.persistence.runtime_publication import append_private_batch
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.runtime.editorial.workflow import (
    combine,
    may_rewrite,
    outcome_ref,
    round_ref,
)
from podgen.writing.duration_views import shortfall
from podgen.writing.model_policy import EXPANSIONS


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
        lambda tx: append_private_batch(journal.repo, tx, journal.project, records),
    )
    return ValidatedOutcome(run_id, outcome, manifest["output_language"])


def read_descriptor(journal, run_id, *, outcome=None):
    """Read the final result and its language without opening the provider archive."""
    ref = outcome_ref(run_id)
    manifest = run_manifest_ref(run_id)
    with read_connection(journal.repo) as tx:
        journal.authorize(tx)
        row = one(
            tx,
            """SELECT w.actor_id,w.manifest_id,r.record_id FROM writing_runs w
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
    return ValidatedOutcome(run_id, outcome, settings["output_language"])


def decide(manifest, index, readings, script):
    command = manifest["command"]
    gap = shortfall(manifest.get("solo_word_budget"), script)
    decision = combine(readings)
    status = decision["recommendation"]
    if status == "revise":
        # A timing exception must never block an otherwise eligible correction.
        status = None if may_rewrite(command, index, readings) else "revision_limit_exhausted"
    elif gap and status == "keep":
        if index == 0 and EXPANSIONS["revise-1"] in manifest["stages"]:
            # When there are no repairs, the first revision can develop the draft directly.
            return expansion_decision(gap), None
        decision["shortfall"] = gap
    return decision, status


def expansion_decision(gap):
    return dict(recommendation="revise", reason="solo_script_too_short", shortfall=gap)
