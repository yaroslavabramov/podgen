"""Anchor and selection repairs of rejected readings."""

import json
from copy import deepcopy

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.turns import REVIEW_REPAIRS, attempt_identity, rejected_output, request_payload
from podgen.runtime.editorial.workflow import base_stage, is_reading, load_unique_json, output_model
from podgen.runtime.models.reader_transport import temporary_background
from podgen.runtime.requests.compiler import indexed_script
from podgen.writing.anchor_selection import AnchorChoices, AnchorRepairPlan
from podgen.writing.reading_audit.consistency import LINK_ERRORS
from podgen.writing.reading_audit.link_repair import LinkChoices, LinkRepairPlan
from podgen.writing.revision import verification
from podgen.writing.roles import WriteOutput


def replace_input(body, instructions, payload):
    import json

    from podgen.writing.projections import validate_model_content

    validate_model_content(
        dict(instructions=instructions, input=payload, schema=body["text"]["format"]["schema"])
    )
    body["instructions"] = instructions
    if body.get("tools"):
        body.update(tools=[], tool_choice="none", parallel_tool_calls=False)
        body.pop("include", None)
    body["input"] = [
        dict(
            role="user",
            content=[
                dict(
                    type="input_text",
                    text=json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                )
            ],
        )
    ]


def anchor_payload(plan):
    original = plan.as_payload()
    selected = set()
    for broken, row in zip(plan.broken, original["invalid_anchors"], strict=True):
        anchor = plan.feedback.anchored_groups()[broken.group][broken.entry].anchors[broken.anchor]
        indices = {i for i, utterance in enumerate(plan.draft.utterances) if anchor.quote in utterance.text}
        if anchor.utterance_index < len(plan.draft.utterances):
            indices.add(anchor.utterance_index)
        # Offer exact complete/sentence ranges only in addressable relevant utterances.
        choices = [passage.selector_id for passage in plan.passages if passage.utterance_index in indices]
        row["selector_ids"] = choices
        selected.update(choices)
    return dict(
        invalid_anchors=original["invalid_anchors"],
        selectors=[row for row in original["selectors"] if row["selector_id"] in selected],
    )


def _ref(row):
    return RuntimeRef(record_kind="tool_execution", record_id=row["request_record_id"]).model_dump(
        mode="json"
    )


def _record(journal, row, run_id, stage):
    record = journal.read(RuntimeRef.model_validate(_ref(row)))
    body = journal.request(row)
    if (
        row["run_id"] != run_id
        or row["stage"] != stage
        or record.get("contract") != "model-request-v1"
        or record.get("run_id") != str(run_id)
        or record.get("stage") != stage
        or record.get("invocation_id") != str(row["invocation_id"])
        or record.get("operation_kind") != row["operation_kind"]
        or record.get("attempt_kind") != row["attempt_kind"]
        or body.get("metadata", {}).get("podgen_run_id") != str(run_id)
        or body.get("metadata", {}).get("podgen_stage") != stage
        or body.get("metadata", {}).get("podgen_invocation_id") != str(row["invocation_id"])
    ):
        raise Conflict("revision_verification_request_lineage_mismatch")
    return record, body


def semantic_request(journal, run_id, stage, invocation, context, script, output):
    """Do not treat an address-selection request as a new editorial commission."""
    if invocation["run_id"] != run_id or invocation["stage"] != stage:
        raise Conflict("revision_verification_request_lineage_mismatch")
    if invocation["operation_kind"] == "role":
        return _role_commission(journal, invocation)
    if invocation["operation_kind"] not in REVIEW_REPAIRS:
        raise Conflict("revision_verification_request_lineage_mismatch")
    rows = journal.attempts(run_id, stage)
    by_id = {row["invocation_id"]: row for row in rows}
    if (
        len(by_id) != len(rows)
        or len({row["attempt_index"] for row in rows}) != len(rows)
        or by_id.get(invocation["invocation_id"]) != invocation
    ):
        raise Conflict("revision_verification_request_lineage_mismatch")
    chain, seen, row = [], set(), invocation
    while True:
        if row["invocation_id"] in seen:
            raise Conflict("revision_verification_request_lineage_mismatch")
        seen.add(row["invocation_id"])
        record, body = _record(journal, row, run_id, stage)
        chain.append((row, record, body))
        parent = by_id.get(row["parent_invocation_id"])
        if row["parent_invocation_id"] is None:
            if row["attempt_index"] != 0 or record.get("parent_request_ref") is not None:
                raise Conflict("revision_verification_request_lineage_mismatch")
            break
        if (
            parent is None
            or parent["attempt_index"] >= row["attempt_index"]
            or record.get("parent_request_ref") != _ref(parent)
        ):
            raise Conflict("revision_verification_request_lineage_mismatch")
        row = parent
    if chain[0][1]["context"] != context:
        raise Conflict("revision_verification_request_lineage_mismatch")
    for (child, saved, body), (parent, previous, parent_body) in zip(chain[:-1], chain[1:], strict=True):
        if child["operation_kind"] == parent["operation_kind"]:
            if saved["context"] != previous["context"]:
                raise Conflict("revision_verification_request_lineage_mismatch")
            if child["operation_kind"] == "role" and "source_tool_resume" in saved.get("authorization", {}):
                # A source retry starts at its exact refused/unsent physical turn,
                # retaining paid tool history rather than repeating the first request.
                from podgen.runtime.editorial.turns import failed_request

                request = failed_request(journal, parent)
                resume = saved["authorization"]["source_tool_resume"]
                if resume["turn_index"] != request["turn_index"] or {
                    k: v for k, v in body.items() if k != "metadata"
                } != {k: v for k, v in journal.request(request).items() if k != "metadata"}:
                    raise Conflict("revision_verification_request_lineage_mismatch")
            elif {k: v for k, v in body.items() if k != "metadata"} != {
                k: v for k, v in parent_body.items() if k != "metadata"
            }:
                raise Conflict("revision_verification_request_lineage_mismatch")
        elif (
            child["attempt_kind"] not in REVIEW_REPAIRS
            or child["operation_kind"] != child["attempt_kind"]
            or parent["operation_kind"] != "role"
            or saved["context"].get("parent_request_ref") != _ref(parent)
            or saved["context"].get("draft_ref") != previous["context"]["script_ref"]
            or any(saved["context"].get(k) != v for k, v in previous["context"].items())
        ):
            raise Conflict("revision_verification_request_lineage_mismatch")
    original = next((item for item in chain if item[0]["operation_kind"] == "role"), None)
    if original is None:
        raise Conflict("revision_verification_request_lineage_mismatch")

    # Replay the existing deterministic repair against the rejected role response,
    # including its saved plan, selectors and choices. Editorial prose is unchanged.

    completed = journal.output(invocation)
    if (
        completed["request_ref"] != _ref(invocation)
        or completed["output"] != output
        or completed.get("repair_choices") is None
    ):
        raise Conflict("revision_verification_repaired_output_mismatch")
    repaired, _ = apply_review_repair(
        journal, invocation, json.dumps(completed["repair_choices"], ensure_ascii=False), draft=script
    )
    expected_repaired = completed["wire_output"] if "reading_audit" in completed else output
    if repaired != expected_repaired:
        raise Conflict("revision_verification_repaired_output_mismatch")
    return _role_commission(journal, original[0])


def _role_commission(journal, invocation):
    """Physical source recovery retains service messages, not a new commission."""
    from podgen.runtime.editorial.turns import commission_invocation

    return journal.request(commission_invocation(journal, invocation))


def compile_selection(original, request, plan, manifest):
    links = isinstance(plan, LinkRepairPlan)
    kind = "link_repair" if links else "anchor_repair"
    pinned = manifest.get(kind + "_instructions")
    if (
        not isinstance(pinned, dict)
        or set(pinned) != {"version", "body"}
        or not isinstance(pinned["version"], str)
        or not isinstance(pinned["body"], str)
        or not pinned["body"].strip()
    ):
        raise ContractError("invalid_pinned_" + kind + "_instructions")
    body = deepcopy(request)
    index = original["attempt_index"] + 1
    invocation_id = attempt_identity(original["run_id"], original["stage"], index, kind, original)
    body["metadata"].update(
        podgen_invocation_id=str(invocation_id),
        podgen_attempt_index=str(index),
        podgen_parent_invocation_id=str(original["invocation_id"]),
    )
    body["text"]["format"] = dict(
        type="json_schema",
        name="reader_links" if links else "anchor_choices",
        schema=(LinkChoices if links else AnchorChoices).model_json_schema(),
        strict=True,
    )
    # A repair is a small standalone selection, even for a background reading.
    if temporary_background(body):
        body["background"] = False
    replace_input(body, pinned["body"], plan.as_payload() if links else anchor_payload(plan))
    return body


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
