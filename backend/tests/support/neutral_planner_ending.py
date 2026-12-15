"""Shared neutral planner ending test inputs and helpers."""

from podgen.runtime.evaluation.role_schema import response_schema


def schema(stage, version):
    return response_schema(
        stage,
        "editorial-role-packets/1",
        planning_ending_guidance=version,
        planning_output_contract="planning-story-choice/1",
        plan_review_schema_version="plan-review-preserve/1",
    )
