"""One bounded selection repair per reading, with immutable editorial judgments."""

from copy import deepcopy

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.requests.compiler import indexed_script
from podgen.writing.anchor_selection import AnchorChoices, AnchorRepairPlan
from podgen.writing.reading_audit.consistency import LINK_ERRORS
from podgen.writing.reading_audit.link_repair import LinkChoices, LinkRepairPlan
from podgen.writing.revision import verification
from podgen.writing.roles import WriteOutput

from .attempts import REVIEW_REPAIRS
from .contracts import RunFailure
from .reading_workflow import base_stage, is_reading
from .rejected_output import rejected_output
from .repair_request import compile_selection
from .request_payload import request_payload
from .validation import load_unique_json
from .workflow import output_model


def eligible(attempt, manifest):
    if attempt["operation_kind"] != "role" or attempt["status"] != "validation_failed":
        return False
    code = attempt.get("failure_code") or ""
    if code.startswith("audit_"):
        return (
            base_stage(attempt["stage"]) == "reader-review"
            and code in LINK_ERRORS
            and "link_repair_instructions" in manifest
        )
    return is_reading(attempt["stage"])


def _rejected_feedback(journal, original, manifest):
    if not eligible(original, manifest):
        raise RunFailure("review_repair_not_eligible")
    feedback, request, _ = rejected_output(
        journal,
        original,
        output_model(original["stage"]),
        code="review_repair_not_eligible",
    )
    recheck = verification.applies(original["stage"], manifest.get(verification.KEY))
    expected_mode = (
        "script_only" if base_stage(original["stage"]) == "reader-review" and not recheck else "informed"
    )
    if feedback.reading_mode != expected_mode:
        raise RunFailure("review_repair_not_eligible")
    return feedback, request


def _plan(journal, original, draft, manifest):
    feedback, request = _rejected_feedback(journal, original, manifest)
    if original.get("failure_code") in LINK_ERRORS:
        plan = LinkRepairPlan.build(feedback)
        if plan is None or original["failure_code"] not in plan.errors:
            raise RunFailure("review_link_repair_not_eligible")
    else:
        plan = AnchorRepairPlan.build(WriteOutput.model_validate(draft), feedback)
        if not plan.broken:
            raise RunFailure("review_repair_not_eligible")
    if original["input_tokens"] is None:
        raise RunFailure("review_repair_usage_unknown")
    payload = request_payload(request)
    if payload.get("draft", payload.get("script")) != indexed_script(draft):
        raise RunFailure("review_repair_draft_binding_mismatch")
    return plan, request


def prepare_review_repair(journal, original, *, draft, draft_ref, guard, manifest=None):
    guard()
    attempts = journal.attempts(original["run_id"], original["stage"])
    current = next((row for row in attempts if row["invocation_id"] == original["invocation_id"]), None)
    if current is None or any(
        current[field] != original[field]
        for field in ("request_record_id", "attempt_index", "operation_kind")
    ):
        raise RunFailure("review_repair_not_eligible")
    # The gateway commits provider binding and usage without mutating its
    # caller's descriptor. Recovery uses this exact attempt's saved state,
    # including the response captured earlier in this same process.
    original = current
    repairs = [row for row in attempts if row["operation_kind"] in REVIEW_REPAIRS]
    if repairs:
        return repairs[-1]
    if manifest is None:
        manifest = journal.manifest(original["run_id"])
    plan, request = _plan(journal, original, draft, manifest)
    links = isinstance(plan, LinkRepairPlan)
    kind = "link_repair" if links else "anchor_repair"
    body = compile_selection(original, request, plan, manifest)
    context = deepcopy(
        journal.read(RuntimeRef(record_kind="tool_execution", record_id=original["request_record_id"]))[
            "context"
        ]
    )
    context.update(
        parent_request_ref=RuntimeRef(
            record_kind="tool_execution", record_id=original["request_record_id"]
        ).model_dump(mode="json"),
        draft_ref=draft_ref,
        repair_plan_hash=digest(plan.as_payload()),
        **{kind + "_instructions_version": manifest[kind + "_instructions"]["version"]},
        recovery=dict(
            kind="finding-link-selection-v1" if links else "exact-anchor-selection-v1",
            maximum_repair_attempts=1,
            authorized_actor_id=str(journal.repo.actor_id),
        ),
    )
    invocation = journal.prepare(
        original["run_id"],
        original["stage"],
        body,
        context,
        attempt_index=original["attempt_index"] + 1,
        attempt_kind=kind,
        operation_kind=kind,
        parent_invocation_id=original["invocation_id"],
    )
    journal.event(
        invocation,
        kind + "_authorized",
        data=dict(
            parent_invocation_id=str(original["invocation_id"]),
            actor_id=str(journal.repo.actor_id),
            **(
                {"errors": plan.errors}
                if links
                else {"invalid_anchors": plan.as_payload()["invalid_anchors"]}
            ),
            maximum_repair_attempts=1,
        ),
    )
    return invocation


def apply_review_repair(journal, invocation, raw, *, draft, manifest=None):
    attempts = journal.attempts(invocation["run_id"], invocation["stage"])
    origin = next((row for row in attempts if row["attempt_kind"] in REVIEW_REPAIRS), None)
    original = next(
        (row for row in attempts if origin and row["invocation_id"] == origin["parent_invocation_id"]), None
    )
    if origin is None or original is None or invocation["operation_kind"] != origin["attempt_kind"]:
        raise ContractError("review_repair_parent_mismatch")
    if manifest is None:
        manifest = journal.manifest(original["run_id"])
    plan, request = _plan(journal, original, draft, manifest)
    request_record = journal.read(
        RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"])
    )
    if request_record["context"]["repair_plan_hash"] != digest(plan.as_payload()):
        raise ContractError("review_repair_plan_changed")
    if invocation["operation_kind"] == "link_repair":
        if not isinstance(plan, LinkRepairPlan) or journal.request(origin) != compile_selection(
            original, request, plan, manifest
        ):
            raise ContractError("link_repair_plan_changed")
        choices = LinkChoices.model_validate(load_unique_json(raw))
        return plan.apply(choices).model_dump(mode="json"), choices.model_dump(mode="json")
    if not isinstance(plan, AnchorRepairPlan):
        raise ContractError("review_repair_parent_mismatch")
    try:
        load_unique_json(raw)
    except ValueError:
        raise ContractError("invalid_anchor_choices_json") from None
    choices = AnchorChoices.model_validate_json(raw)
    if request_record["context"].get("role_input_contract") == "editorial-role-packets/1":
        repair_request = journal.request(invocation)
        offered = request_payload(repair_request)
        allowed = {row["anchor_id"]: set(row["selector_ids"]) for row in offered["invalid_anchors"]}
        for choice in choices.choices:
            if choice.selector_id is not None and choice.selector_id not in allowed.get(
                choice.anchor_id, set()
            ):
                raise ContractError("unoffered_anchor_selector", choice.anchor_id)
    repaired = plan.apply(choices)
    return repaired.model_dump(mode="json"), choices.model_dump(mode="json")
