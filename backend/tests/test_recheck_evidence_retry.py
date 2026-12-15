"""The bounded-evidence retry of a recheck that did not fit: lineage and the exact request swap."""

import json
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict
from podgen.runtime.evaluation.attempts import validate_lineage, validate_preparation
from podgen.runtime.evaluation.recheck_evidence_recovery import KIND, replace_previous_evidence


def row(index, kind="role", parent=None, status="tool_running"):
    return dict(
        invocation_id=uuid4(),
        attempt_index=index,
        attempt_kind=kind,
        operation_kind="role",
        status=status,
        parent_invocation_id=parent["invocation_id"] if parent else None,
        parent_attempt_index=parent["attempt_index"] if parent else None,
    )


def test_one_retry_over_an_unsent_recheck_and_only_for_a_factual_recheck():
    first = row(0)
    assert validate_preparation([first], "fact-review-1", 1, KIND, "role", first["invocation_id"]) == first
    retry = row(1, KIND, first, status="prepared")
    validate_lineage([first, retry], "fact-review-1")
    with pytest.raises(Conflict):  # never a second one
        validate_preparation([first, retry], "fact-review-1", 2, KIND, "role", retry["invocation_id"])
    for stage in ("fact-review", "reader-review-1"):
        with pytest.raises(Conflict):
            validate_preparation([first], stage, 1, KIND, "role", first["invocation_id"])
    with pytest.raises(Conflict):  # a completed reading is not retried this way
        validate_preparation([row(0, status="completed")], "fact-review-1", 1, KIND, "role", None)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def test_only_the_evidence_list_changes_in_the_sent_commission():
    old = dict(phase="recheck", previous_evidence=[dict(evidence_id="H1", content=dict(text="long"))])
    new = dict(old, previous_evidence=[dict(evidence_id="H1", source_id="S1", start=0, end=4)])
    other = dict(type="input_text", text=encode(dict(script=dict(utterances=[]))))
    audit = dict(type="input_text", text=encode(dict(audit_context=dict(old, packet_evidence_index=[1]))))
    body = dict(input=[dict(role="user", content=[other, audit])])
    replace_previous_evidence(body, old, new)
    parts = body["input"][0]["content"]
    assert parts[0] == other
    sent = json.loads(parts[1]["text"])["audit_context"]
    assert sent == dict(new, packet_evidence_index=[1])
    with pytest.raises(Conflict):  # a request that does not carry the expected view is not rewritten
        replace_previous_evidence(body, old, new)
