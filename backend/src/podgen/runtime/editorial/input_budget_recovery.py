"""Additional input allowance for one request refused before submission."""

from podgen.domain.errors import Conflict
from podgen.writing.projections import SINGLE_INPUT_TOKEN_LIMIT, VISIBLE_BYTES_LIMIT

from .contracts import RunFailure
from .retry import failed_request, lineage, prepare_retry
from .wire_budget import visible_sizes
from .workflow import stages_for

KIND = "input_budget_retry"
DEFAULTS = dict(visible_bytes=VISIBLE_BYTES_LIMIT, input_tokens=SINGLE_INPUT_TOKEN_LIMIT)


def authorize_input_retry(journal, command, target_id, max_bytes, max_tokens, *, guard, allow_create=True):
    stages = journal.attempts_many(command.run_id, stages_for(command))
    for rows in stages.values():
        target = next((r for r in rows if r["invocation_id"] == target_id), None)
        if target is not None:
            break
    else:
        raise RunFailure("input_budget_retry_not_eligible", run_id=command.run_id)
    rejected = failed_request(journal, target)
    if (
        rejected["status"] != "validation_failed"
        or rejected.get("submitted")
        or rejected.get("failure_code")
        not in ("role_visible_byte_budget_exceeded", "role_input_token_budget_exceeded")
    ):
        raise RunFailure("input_budget_retry_not_eligible", run_id=command.run_id, invocation_id=target_id)
    measured = visible_sizes(journal.request(rejected))
    prior = turn_input_limits(journal, target, rejected.get("turn_index"))
    limits = dict(
        visible_bytes=prior["visible_bytes"] if max_bytes is None else max_bytes,
        input_tokens=prior["input_tokens"] if max_tokens is None else max_tokens,
    )
    if any(type(v) is not int or v < prior[k] for k, v in limits.items()) or limits == prior:
        raise RunFailure("input_budget_allowance_invalid", run_id=command.run_id)
    if limits["visible_bytes"] < measured["total"] or limits["input_tokens"] < (
        rejected["input_tokens"] or 0
    ):
        raise RunFailure("input_budget_allowance_too_small", run_id=command.run_id, invocation_id=target_id)
    child = next(
        (r for r in rows if r["attempt_kind"] == KIND and r["parent_invocation_id"] == target_id), None
    )
    if child is not None:
        if journal.request_record(child)["authorization"]["limits"] != limits:
            raise Conflict("input_budget_allowance_changed")
        return child
    if not allow_create or rows[-1]["invocation_id"] != target_id:
        raise RunFailure("input_budget_retry_not_current", run_id=command.run_id, invocation_id=target_id)
    guard()
    return prepare_retry(journal, target, rejected, KIND, limits=limits)


def effective_limits(journal, row, *, manifest=None):
    return turn_input_policy(journal, row, manifest=manifest)[None]


def turn_input_policy(journal, root, *, manifest=None, ancestors=None):
    manifest = manifest if manifest is not None else journal.manifest(root["run_id"])
    policy = {None: manifest.get("role_input_budget", DEFAULTS).copy()}
    for ancestor in ancestors if ancestors is not None else lineage(journal, root):
        if ancestor["attempt_kind"] == KIND:
            grant = journal.request_record(ancestor)["authorization"]
            index = grant.get("source_tool_resume", {}).get("turn_index")
            policy[index] = grant["limits"]
    return policy


def turn_input_limits(journal, root, turn_index):
    policy = turn_input_policy(journal, root)
    return policy.get(turn_index, policy[None])
