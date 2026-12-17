"""Resume the last physical request of a stage using its saved state."""

from copy import deepcopy

from podgen.domain.errors import Conflict, RunFailure
from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
from podgen.runtime.requests.source_tool_contract import applies

from .attempts import attempt_identity


def failed_request(journal, root):
    if root["operation_kind"] != "role" or not applies(
        root["stage"], journal.manifest(root["run_id"]).get(TOOL_KEY)
    ):
        return root
    from .model_turns import rows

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
    retries = {"credit_retry", "input_budget_retry", "total_input_retry", "technical_retry"}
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
