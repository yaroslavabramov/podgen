"""Immutable attempt lineage: operational retries never turn into an extra semantic repair."""

from uuid import uuid5

from podgen.domain.errors import Conflict
from podgen.domain.technical_recovery_policy import MAX_STAGE_REPLACEMENTS, STATES

from .reading_workflow import base_stage, is_reading

REVIEW_REPAIRS = frozenset({"anchor_repair", "link_repair"})


def attempt_identity(run_id, stage, index, kind, parent):
    if index == 0:
        return uuid5(run_id, "invocation:" + stage)
    if kind in REVIEW_REPAIRS:
        return uuid5(run_id, "invocation:" + stage + ":" + kind.replace("_", "-") + ":1")
    if kind == "total_input_retry":
        return uuid5(parent["invocation_id"], "total-input-budget-retry:1")
    if kind == "technical_retry":
        return uuid5(parent["invocation_id"], "technical-recovery:1")
    if kind == "recheck_evidence_retry":
        return uuid5(parent["invocation_id"], "recheck-evidence-retry:1")
    raise Conflict("unknown_attempt_kind")


def validate_preparation(rows, stage, index, kind, operation, parent_id):
    parent = next((row for row in rows if row["invocation_id"] == parent_id), None)
    if index == 0:
        valid = not rows and kind == "role" and operation == "role" and parent_id is None
    elif parent and rows[-1]["invocation_id"] == parent_id and index == rows[-1]["attempt_index"] + 1:
        if kind in REVIEW_REPAIRS:
            valid = (
                is_reading(stage)
                and operation == kind
                and (kind == "anchor_repair" or base_stage(stage) == "reader-review")
                and parent["operation_kind"] == "role"
                and parent["status"] == "validation_failed"
                and not any(row["attempt_kind"] in REVIEW_REPAIRS for row in rows)
            )
        elif kind == "total_input_retry":
            valid = (
                operation == parent["operation_kind"] == "role" and parent["status"] == "validation_failed"
            )
        elif kind == "technical_retry":
            valid = (
                operation == parent["operation_kind"]
                and parent["status"] in STATES
                and sum(row["attempt_kind"] == "technical_retry" for row in rows) < MAX_STAGE_REPLACEMENTS
            )
        elif kind == "recheck_evidence_retry":
            valid = (
                stage.startswith("fact-review-")
                and operation == parent["operation_kind"] == "role"
                and parent["status"] in ("tool_running", "prepared")
                and not any(row["attempt_kind"] == "recheck_evidence_retry" for row in rows)
            )
        else:
            valid = False
    else:
        valid = False
    if not valid:
        raise Conflict("invalid_attempt_parent")
    return parent
