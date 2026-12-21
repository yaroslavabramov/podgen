"""Attempt lineage: identities, retries of a stage and resumption of tool conversations."""

from copy import deepcopy
from uuid import UUID, uuid5

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError, RunFailure
from podgen.domain.technical_recovery_policy import MAX_STAGE_REPLACEMENTS, STATES
from podgen.runtime.editorial.turns import events, rows
from podgen.runtime.editorial.workflow import base_stage, is_reading, load_unique_json
from podgen.runtime.models.response_content import binding_error, output_text
from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
from podgen.runtime.requests.source_tool_contract import applies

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


class MaterialPending(RunFailure):
    """Keep the standalone writing API's suspension code and the exact resume target."""

    def __init__(self, root, result):
        super().__init__(
            "source_material_handoff_pending",
            run_id=root["run_id"],
            invocation_id=root["invocation_id"],
        )
        self.stage = root["stage"]
        self._result = result

    def research_child(self) -> UUID:
        # A standalone tool may wait for a manual source. Only a bound
        # commission permits the episode coordinator to schedule paid work.
        if self._result.get("contract") not in ("targeted-research-handoff/1", "targeted-research-handoff/2"):
            raise ContractError("episode_research_handoff_missing")
        return UUID(self._result["child_run_id"])


def saved_text(journal, original, *, code):
    """The exact output text of a completed, rejected role or anchor-selection response."""
    if (
        original["status"] != "validation_failed"
        or original["operation_kind"] not in ("role", "anchor_repair")
        or not original["provider_response_id"]
    ):
        raise RunFailure(code)
    request = journal.request(original)
    identity = original.get("response_record_id")
    if not identity:
        raise RunFailure(code)
    ref = RuntimeRef(record_kind="tool_execution", record_id=identity)
    record = journal.read(ref)
    # The response belongs to the physical tool request. A retry still uses
    # the role's initial request, including its original tool declarations.
    actual = request
    if turn := record.get("data", {}).get("turn_request_ref"):
        actual = journal.request(dict(request_record_id=RuntimeRef.model_validate(turn).record_id))
    try:
        response = load_unique_json(journal.read_blob(ref, BlobRef.model_validate(record["response_blob"])))
        if response["status"] != "completed" or binding_error(
            response, actual, original["provider_response_id"]
        ):
            raise ValueError()
        text = output_text(
            response, web_search=any(t.get("type") == "web_search" for t in request.get("tools", []))
        )
        load_unique_json(text)
        return text, request, ref
    except (ValueError, TypeError, KeyError):
        raise RunFailure(code) from None


def rejected_output(journal, original, model, *, code):
    if original["operation_kind"] != "role":
        raise RunFailure(code)
    text, request, ref = saved_text(journal, original, code=code)
    try:
        return model.model_validate_json(text), request, ref
    except ValueError:
        raise RunFailure(code) from None


def original_invocation(journal, invocation):
    current = invocation
    seen = set()
    while current["operation_kind"] != "role":
        if current["invocation_id"] in seen or current.get("parent_invocation_id") is None:
            raise Conflict("source_tool_origin_missing")
        seen.add(current["invocation_id"])
        current = next(
            (
                row
                for row in journal.attempts(current["run_id"], current["stage"])
                if row["invocation_id"] == current["parent_invocation_id"]
            ),
            None,
        )
        if current is None:
            raise Conflict("source_tool_origin_missing")
    return current


def successful_read_passages(journal, invocation):
    root = original_invocation(journal, invocation)

    return [
        record["data"]["result"]["passage"]
        for ancestor in lineage(journal, root)
        for record in events(journal, ancestor, kinds={"source_tool_result"})
        if record["event_kind"] == "source_tool_result"
        and record["data"]["name"] == "read_source"
        and "passage" in record["data"]["result"]
        and "error" not in record["data"]["result"]
    ]


def commission_invocation(journal, invocation):
    """The first role attempt owns the semantic assignment across operational retries."""
    root = original_invocation(journal, invocation)

    return lineage(journal, root)[0]


def failed_request(journal, root):
    if root["operation_kind"] != "role" or not applies(
        root["stage"], journal.manifest(root["run_id"]).get(TOOL_KEY)
    ):
        return root

    turns = rows(journal, root)
    if not turns or turns[-1]["status"] != root["status"]:
        raise RunFailure(
            "source_tool_retry_not_eligible", run_id=root["run_id"], invocation_id=root["invocation_id"]
        )
    return turns[-1]


def prepare_retry(journal, parent, request, attempt_kind, *, metadata=None, **details):
    run, stage = parent["run_id"], parent["stage"]
    index = parent["attempt_index"] + 1
    identity = attempt_identity(run, stage, index, attempt_kind, parent)
    body = deepcopy(journal.request(request))
    body["metadata"].update(
        podgen_invocation_id=str(identity),
        podgen_attempt_index=str(index),
        podgen_parent_invocation_id=str(parent["invocation_id"]),
        **(metadata or {}),
    )
    # Before a successful receipt, input_tokens holds the submission estimate.
    # A retry has the same input but no longer has the preceding turn in memory.
    details["reserved_input_tokens"] = request["input_tokens"]
    if "turn_index" in request:
        details["source_tool_resume"] = dict(
            source_root_invocation_id=str(parent["invocation_id"]),
            turn_invocation_id=str(request["invocation_id"]),
            turn_index=request["turn_index"],
        )
    return journal.prepare(
        run,
        stage,
        body,
        journal.request_record(parent)["context"],
        attempt_index=index,
        parent_invocation_id=parent["invocation_id"],
        attempt_kind=attempt_kind,
        operation_kind=parent["operation_kind"],
        authorization=details,
    )


def lineage(journal, root):
    """Operational parents supply receipts only; independent editorial repairs use their own origin."""
    result, seen = [root], {root["invocation_id"]}
    retries = {"total_input_retry", "technical_retry"}
    if root["attempt_kind"] not in retries:
        return result
    rows = {row["invocation_id"]: row for row in journal.attempts(root["run_id"], root["stage"])}
    while root["attempt_kind"] in retries:
        root = rows.get(root["parent_invocation_id"])
        if root is None or root["invocation_id"] in seen:
            raise Conflict("source_tool_resume_origin_missing")
        seen.add(root["invocation_id"])
        result.append(root)
    return list(reversed(result))


def resume_lineage(journal, ancestors, *, receipt_metadata=None):
    """Carry only the previous model turn and the source results needed by the new request."""
    if len(ancestors) == 1:
        return 0, []
    parent, current = ancestors[-2:]
    auth = journal.request_record(current)["authorization"]
    resume = auth.get("source_tool_resume") or {}
    if resume.get("source_root_invocation_id") != str(parent["invocation_id"]):
        raise Conflict("source_tool_resume_authorization_mismatch")
    if receipt_metadata is None:
        records = [
            record
            for ancestor in ancestors[:-1]
            for record in events(journal, ancestor, kinds={"source_tool_result"})
        ]
    else:
        owners = {str(ancestor["invocation_id"]) for ancestor in ancestors[:-1]}
        records = [
            {"data": entry.data}
            for entry in receipt_metadata
            if entry.invocation_id in owners and entry.kind == "source_tool_result"
        ]
    records.sort(key=lambda record: record["data"]["call_index"])
    if [record["data"]["call_index"] for record in records] != list(range(len(records))):
        raise Conflict("source_tool_resume_receipts_changed")
    return resume["turn_index"], records
