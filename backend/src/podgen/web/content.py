"""Model-independent public views of exact retained editorial and media artifacts."""

from uuid import UUID, uuid5

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production import review
from podgen.persistence.database import query
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.evaluation.audio.fidelity.processing import revisions
from podgen.runtime.evaluation.audio.subject_contracts import AudioSubject
from podgen.runtime.evaluation.audio.subjects import audio_subject
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.planning import clearance_ref
from podgen.runtime.evaluation.reading_validation import read_descriptor


def editorial(repo, project, row):
    run_id = row["progress"].get("writing_run_id")
    if not run_id:
        return dict(plan=None, script=None)
    journal = EvaluationJournal(repo, project)
    run_id = UUID(run_id)
    if journal.run(run_id) is None:
        return dict(plan=None, script=None)
    ref = clearance_ref(run_id)
    with repo.database.read_transaction() as tx:
        journal.authorize(tx)
        exists = query(
            tx,
            "SELECT 1 FROM runtime_records WHERE project_id=:p AND record_id=:r",
            p=project,
            r=ref.record_id,
        ).first()
    plan = None
    if exists:
        clearance = journal.read(ref)
        candidate, assessment = journal.read_many(
            [
                RuntimeRef.model_validate(clearance["candidate_plan_ref"]),
                RuntimeRef.model_validate(clearance["plan_review_ref"]),
            ]
        )
        plan = dict(candidate=candidate["output"], review=assessment["output"])
    descriptor = read_descriptor(journal, run_id)
    return dict(plan=plan, script=descriptor.outcome["output"] if descriptor else None)


def sources(repo, project, row):
    values = []
    for identity in row["progress"].get("research_jobs", []):
        journal = ResearchJournal(repo, project, UUID(identity))
        result = journal.get("result")
        if result:
            # Provider citations are explicitly not promoted to proof of local acquisition.
            values.extend(result["material"]["reported_sources"])
    return dict(sources=values, provenance="Reported by research; local reading is not inferred.")


def master(repo, project, row):
    if row["progress"].get("audio_verification"):
        _, audio, _, binding = review.context(repo, project, row)
    else:
        from podgen.runtime.evaluation.audio.journal import AudioJournal

        if row["status"] not in ("assembled", "accepted") or not row["progress"].get("assembly_ref"):
            raise ContractError("episode_master_unavailable")
        audio = AudioJournal(repo, project, uuid5(row["run_id"], "audio-render/1"))
        binding = dict(kind="assembly", ref=row["progress"]["assembly_ref"])
    subject = AudioSubject.model_validate(binding)
    resolved = audio_subject(audio, subject)
    return audio, subject, resolved


def findings(repo, project, row):
    config, audio, verification, current = review.context(repo, project, row)
    audit = review.final_audit(audio, config, verification)
    from podgen.runtime.evaluation.audio.fidelity.contracts import prefix

    manifest = audio.get(prefix(audit.audit_id) + ":manifest")
    rate = manifest["transport_proof"]["sample_rate_hz"]
    records = revisions(audio, audit.audit_id)
    active = records[-1] if records else None
    report = active["result"]["report"] if active and active["result"] else None
    if report is None:
        raise ContractError("audio_findings_unavailable")
    repaired = row["progress"].get("audio_repairs")
    # Findings remain inspectable after repair, but cannot be applied to the replacement master.
    return dict(
        candidates=[
            {
                "id": c["candidate_id"],
                "route": c["review_route"],
                "expected": " ".join(t["text"] for t in c["expected_tokens"]),
                "recognized": " ".join(t["text"] for t in c["recognized_tokens"]),
                "start_seconds": c["audio_range"]["start_frame"] / rate,
                "end_seconds": c["audio_range"]["end_frame"] / rate,
            }
            for c in report["candidates"]
            if c["kind"] == "script_discrepancy"
        ],
        can_repair=row["status"] == "assembled" and current == verification["master"],
        matches_current_master=current == verification["master"],
        repairs=repaired["proposals"] if repaired else [],
    )


def media_path(repo, project, row):
    audio, binding, subject = master(repo, project, row)
    blob = BlobRef.model_validate(subject["audio_blob"])
    # Resolve the subject through the authorized archive, not a browser-supplied storage key.
    # FileObjectStore is the explicit storage capability of this local installation.
    audio.base.authorize_many([binding.ref])
    path = repo.objects._path(project, blob.storage_key)
    if path.stat().st_size != blob.byte_length:
        raise ContractError("blob_integrity_error")
    return path, blob
