"""Synthetic reviews with required and optional edits, with or without a reading audit."""

from copy import deepcopy

from tests.reading_audit_cases import report
from tests.revision_cases import scope
from tests.source_excerpt_cases import data_and_profile


def case(scale):
    materials, plan, _, extra, script, reader, fact, _, profile = data_and_profile()
    script["utterances"].append(
        dict(speaker=script["utterances"][0]["speaker"], text="Optional map comparison.")
    )
    first = dict(utterance_index=0, quote="First observation.")
    last = dict(utterance_index=1, quote="The result follows.")
    optional = dict(utterance_index=2, quote="Optional map comparison.")
    reader["revision_scope"] = scope(
        scale,
        anchors=[first],
        **(
            dict(sequence_ranges=[dict(anchors=[first, last], reason="Required scene order.")])
            if scale == "sequence"
            else {}
        ),
    )
    fact["revision_scope"] = scope("local", anchors=[first])
    for review in (reader, fact):
        review["findings"] = [review["findings"][0]]
        review["findings"][0]["anchors"] = [first]
        spare = deepcopy(review["findings"][0])
        spare.update(
            priority="optional",
            anchors=[optional],
            observation="OPTIONAL_PROBLEM",
            requested_change="OPTIONAL_ACTION",
        )
        review["findings"].append(spare)
        review["strengths"] = [dict(anchors=[first], reason="GENERAL_PRAISE")]
        review["listener_answer"] = "REVIEW_SUMMARY"
        review["duration_note"] = "GENERAL_TIMING_ASSESSMENT"
    return materials, plan, script, dict(reader=reader, fact=fact), profile


def audited_case(scale):
    materials, plan, script, readings, profile = case(scale)
    for origin, review in readings.items():
        audit = report(script, fact=origin == "fact", required=True)
        review.update({key: value for key, value in audit.items() if key not in review})
        review["finding_links"] = [
            dict(finding_index=i, decision_ids=["D1"]) for i in range(len(review["findings"]))
        ]
    for finding in readings["fact"]["findings"]:
        finding["source_read_ids"] = []
    return materials, plan, script, readings, profile
