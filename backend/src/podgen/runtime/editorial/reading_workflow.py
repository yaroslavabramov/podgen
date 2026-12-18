"""Bounded semantic rounds; retries remain physical attempts within one versioned reading."""

from uuid import uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.writing.model_policy import BASES as BASES
from podgen.writing.model_policy import base_stage as base_stage

VERSION = "independent-readings/1"


def round_stage(base, index):
    return base if index == 0 else f"{base}-{index}"


def reading_stages(max_revisions):
    stages = ["draft"]
    for index in range(max_revisions + 1):
        stages.extend(round_stage(base, index) for base in BASES)
        if index < max_revisions:
            stages.append(round_stage("revise", index + 1))
    return tuple(stages)


ALL_READING_STAGES = reading_stages(3)[1:]
REVISION_STAGES = tuple(stage for stage in ALL_READING_STAGES if base_stage(stage) == "revise")


def is_reading(stage):
    return stage == "review" or base_stage(stage) in BASES


def round_ref(run_id, index):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, f"reading-round:{index}"))


def outcome_ref(run_id):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, "independent-reading-outcome"))


def combine(readings, *, consistency_contract=None, shortfall=None):
    from podgen.writing.reading_audit.consistency import validate

    for review in readings.values():
        validate(review, consistency_contract)
    if any(r["research_requests"] or r["recommendation"] == "needs_material" for r in readings.values()):
        return dict(recommendation="needs_material", reason="necessary_material_requested")
    if shortfall:
        return dict(recommendation="revise", reason="solo_script_too_short", shortfall=shortfall)
    if any(
        r["recommendation"] == "revise"
        or any(f["priority"] in ("blocking", "important") for f in r["findings"])
        for r in readings.values()
    ):
        return dict(recommendation="revise", reason="required_changes_from_independent_readings")
    return dict(recommendation="keep", reason="both_independent_readings_keep")
