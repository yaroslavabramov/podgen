"""Independent plan and script views over explicitly retained production children."""

from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.database import query
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.plan_clearance import clearance_ref
from podgen.runtime.editorial.reading_validation import read_descriptor
from podgen.runtime.editorial.reading_workflow import REVISION_STAGES


def plan(repo, project, row):
    progress = row["progress"]
    identities = list(
        dict.fromkeys(
            [
                *progress.get("writing_runs", []),
                *([progress["writing_run_id"]] if progress.get("writing_run_id") else []),
            ]
        )
    )
    if not identities:
        return None
    refs = [clearance_ref(UUID(identity)) for identity in identities]
    journal = WritingJournal(repo, project)
    with repo.database.read_transaction() as tx:
        journal.authorize(tx)
        present = set(
            query(
                tx,
                "SELECT record_id FROM runtime_records WHERE project_id=:p AND record_id=ANY(:ids)",
                p=project,
                ids=[ref.record_id for ref in refs],
            ).scalars()
        )
    ref = next((ref for ref in reversed(refs) if ref.record_id in present), None)
    if ref is None:
        return None
    clearance = repo.get_runtime(project, ref)
    candidate, assessment = repo.get_runtime_many(
        project,
        [RuntimeRef.model_validate(clearance[key]) for key in ("candidate_plan_ref", "plan_review_ref")],
    )
    return dict(candidate=candidate["output"], review=assessment["output"])


def script(repo, project, row):
    run_id = row["progress"].get("writing_run_id")
    if not run_id:
        return None
    journal = WritingJournal(repo, project)
    descriptor = read_descriptor(journal, UUID(run_id))
    if descriptor:
        return _script_view(row, descriptor.outcome["output"], descriptor.outcome["status"] == "keep")
    stages = ("draft", "revise", *REVISION_STAGES)
    grouped = journal.attempts_many(UUID(run_id), stages)
    for stage in reversed(stages):
        attempt = next((attempt for attempt in reversed(grouped[stage]) if attempt["output_record_id"]), None)
        if attempt:
            record = repo.get_runtime(
                project, RuntimeRef(record_kind="tool_execution", record_id=attempt["output_record_id"])
            )
            if ref := record.get("last_script_ref"):
                record = repo.get_runtime(project, RuntimeRef.model_validate(ref))
            if output := record.get("output"):
                return _script_view(row, output, False)
    return None


def editorial(repo, project, row):
    return dict(plan=plan(repo, project, row), script=script(repo, project, row))


def plan_view(repo, project, row):
    """Product plan, separate from complete candidate and reviewer archives."""
    retained = plan(repo, project, row)
    if retained is None:
        return None
    candidate = retained["candidate"].get("plan", retained["candidate"])
    strategy = candidate.get("duration_strategy", {})
    hosts = row["configuration"].get("hosts")
    return dict(
        question=candidate["main_question"],
        checked=retained["review"]["decision"] == "accept",
        acts=[
            dict(
                title=act["title"],
                description=act["listener_question"],
                duration=act.get("estimated_seconds_range"),
            )
            for act in candidate["acts"]
        ],
        ending=candidate["ending"].get("answer_to_deliver") or candidate["ending"].get("last_moment"),
        duration=strategy.get("estimated_seconds_range"),
        hosts=[host["display_name"] for host in hosts["hosts"]]
        if hosts
        else [row["configuration"].get("speaker_label", "Host")],
    )


def _script_view(row, output, checked):
    names = {
        h["speaker_id"]: h["display_name"] for h in (row["configuration"].get("hosts") or {}).get("hosts", [])
    }
    return dict(
        utterances=[dict(u, speaker=names.get(u["speaker"], u["speaker"])) for u in output["utterances"]],
        checked=checked,
    )
