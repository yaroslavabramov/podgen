"""Shared planning roles test inputs and helpers."""

import pytest


@pytest.fixture
def review_payload():
    return {
        "decision": "accept",
        "decision_reason": "The supported answer matches the promise.",
        "listener_answer": "The procedure is explained without inventing a motive.",
        "important_limits": ["The motive is unknown."],
        "strengths": [{"targets": ["/plan/route_summary"], "reason": "A connected explanatory route."}],
        "findings": [],
        "research_requests": [],
        "duration_note": "The range is an estimate, not measured audio.",
    }
