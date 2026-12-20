"""Bounded edits need current intent; archived plans and journals remain lossless."""

import json
from uuid import UUID

from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.evaluation.preview import preview_request
from tests.assignment_cases import audited_case


def test_standalone_rewrite_without_plan_keeps_fact_cards_in_the_changing_part():
    materials, _, script, readings, profile = audited_case("local")
    body = preview_request(
        UUID("00000000-0000-4000-8000-000000000001"),
        "revise-1",
        profile("revise-1"),
        materials,
        draft=script,
        reader_feedback=readings["reader"],
        fact_feedback=readings["fact"],
    )
    value = request_payload(body)
    assert value["support"] and value["revision_tasks"]
    assert "accepted_plan" not in value and "editorial_frame" not in value
    parts = body["input"][0]["content"]
    stop = max(i for i, part in enumerate(parts) if "prompt_cache_breakpoint" in part)
    assert all(not json.loads(part["text"]).get("support") for part in parts[: stop + 1])
    assert json.loads(parts[-1]["text"])["additional_support"] == value["support"]
