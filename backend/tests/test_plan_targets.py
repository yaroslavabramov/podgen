"""Strict review context is shared; only explicitly selected broken addresses can change."""


from podgen.writing.plan_targets import allowed_review_targets
from podgen.writing.planning_roles import PlanningOutput, PlanReviewOutput
from tests.own_plan_provider import proposal, question


def documents():
    plan = PlanningOutput.model_validate(
        proposal(dict(material_catalog=["G1"], speaker_labels=["host"]), "plan")
    )
    review = PlanReviewOutput(
        decision="accept",
        decision_reason="SYNTHETIC decision.",
        listener_answer="SYNTHETIC answer.",
        important_limits=["SYNTHETIC full limit."],
        strengths=[
            dict(
                targets=["/candidate_plan/plan/route_summary", "/plan/acts/0/title"],
                reason="SYNTHETIC connected route.",
            )
        ],
        findings=[
            dict(
                targets=["/candidate_plan/plan/limitations"],
                priority="optional",
                observation="SYNTHETIC limitation.",
                requested_change="SYNTHETIC retain limit.",
                preserve=["SYNTHETIC useful distinction."],
                material_refs=["G1"],
            )
        ],
        research_requests=[question(False)],
        duration_note="SYNTHETIC unmeasured.",
    )
    return plan, review


def test_selector_catalog_escapes_exact_document_keys_and_uses_existing_nodes_only():
    assert allowed_review_targets({"a/b": {"~key": [None, {}]}}) == [
        "/a~1b",
        "/a~1b/~0key",
        "/a~1b/~0key/0",
        "/a~1b/~0key/1",
    ]
