"""Shared dependencies test inputs and helpers."""

from uuid import uuid4

from podgen.domain.contracts.common import HumanProducer
from podgen.domain.contracts.runtime import AcceptanceRecord, DependencyRevalidationEvent
from podgen.domain.contracts.writing import ScriptRevision
from podgen.domain.spoken import spoken_view
from podgen.persistence.decisions import AcceptanceLedger
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.repository import timestamp


def report(f, script, source, disposition="removed", *, replacements=()):
    view = spoken_view(script.ref, ScriptRevision.model_validate(script.payload))
    selectors = [
        dict(script_ref=script.ref.model_dump(mode="json"), selector=u["selector"])
        for u in view["utterances"]
    ]
    claims = f.make(
        "ClaimSet",
        dict(
            script_ref=script.ref.model_dump(mode="json"),
            claims=[],
            coverage=[],
            extraction_profile_ref=f.model.ref.model_dump(mode="json"),
            unresolved_extraction_questions=[],
        ),
    )
    # extraction_profile_ref is a ProcessingProfile, not the writer's model configuration.
    return f.make(
        "VerificationReport",
        dict(
            script_ref=script.ref.model_dump(mode="json"),
            claim_set_ref=claims.ref.model_dump(mode="json"),
            coverage_audit=dict(
                reviewer_run_ids=[str(uuid4())],
                reviewed_script_ranges=selectors,
                findings=[],
                unresolved_omissions=[],
            ),
            claim_reviews=[],
            cross_claim_findings=[],
            source_family_assessment_refs=[],
            calculation_refs=[],
            policy_ref=f.bundle.ref.model_dump(mode="json"),
            recommendation="accepted",
            remaining_work=[],
            dependency_dispositions=[
                dict(
                    prior_input_ref=source.ref.model_dump(mode="json"),
                    current_input_refs=[ref.model_dump(mode="json") for ref in replacements],
                    affected_selectors=selectors,
                    disposition=disposition,
                    basis="ТЕСТ: проверен весь исправленный текст; ошибочная опора больше не используется",
                    checked_against_script_ref=script.ref.model_dump(mode="json"),
                    reviewer_run_id=str(uuid4()),
                )
            ],
        ),
    )


def accepted(f, script, review):
    reviewer = HumanProducer(kind="human_review", review_session_id=uuid4(), rater_id=f.repo.actor_id)
    record = AcceptanceRecord(
        record_id=uuid4(),
        subject_ref=script.ref,
        check_kind="factual",
        decision="accepted",
        policy_ref=f.bundle.ref,
        reviewed_input_refs=[review.ref],
        assessment_scope=None,
        findings=[],
        reviewer_ref=reviewer,
        created_at=timestamp(),
    )
    AcceptanceLedger(f.repo).append(f.project, record)
    return record


def event_for(f, script, review, acceptance, source):
    body = review.payload["dependency_dispositions"][0]
    return DependencyRevalidationEvent(
        event_id=uuid4(),
        subject_ref=script.ref,
        assessment_ref=review.ref,
        authority=dict(kind="acceptance_record", record_id=acceptance.record_id),
        dispositions=[
            dict(
                prior_input_ref=source.ref,
                current_input_refs=body["current_input_refs"],
                disposition=body["disposition"],
                subject_selectors=body["affected_selectors"],
                basis=body["basis"],
            )
        ],
        expected_validity_version=DependencyLedger(f.repo).validity_version(f.project),
        policy_ref=f.bundle.ref,
        created_at=timestamp(),
    )
