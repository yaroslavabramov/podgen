"""One explicit local input allowance, bound to an exact unsent request and its evidence."""

from copy import deepcopy
from uuid import uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.writing.projections import SINGLE_INPUT_TOKEN_LIMIT, VISIBLE_BYTES_LIMIT

from .contracts import RunFailure
from .input_budget_evidence import request_record, unsent_evidence
from .turn_evidence import evidence_target, lineage, resume_authorization, retry_request
from .workflow import stages_for

KIND = "input_budget_retry"
AUTHORIZATION = "input-budget-retry/1"
DEFAULTS = dict(visible_bytes=VISIBLE_BYTES_LIMIT, input_tokens=SINGLE_INPUT_TOKEN_LIMIT)


def authorize_input_retry(journal, command, target_id, max_bytes, max_tokens, *, guard, allow_create=True):
    for stage in stages_for(command):
        rows = journal.attempts(command.run_id, stage)
        target = next((r for r in rows if r["invocation_id"] == target_id), None)
        if target is not None:
            break
    else:
        raise RunFailure("input_budget_retry_not_eligible", run_id=command.run_id)
    evidence, measured = unsent_evidence(journal, target)
    physical = evidence_target(journal, target)
    rejected = physical[1] if physical else target
    prior = (
        turn_input_limits(journal, target, rejected["turn_index"])
        if physical
        else effective_limits(journal, target)
    )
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
        if request_record(journal, child)["authorization"]["limits"] != limits:
            raise Conflict("input_budget_allowance_changed")
        return child
    if not allow_create or rows[-1]["invocation_id"] != target_id:
        raise RunFailure("input_budget_retry_not_current", run_id=command.run_id, invocation_id=target_id)
    guard()
    body = deepcopy(retry_request(journal, target))
    new_id = uuid5(target_id, "input-budget-retry:1")
    index = target["attempt_index"] + 1
    body["metadata"].update(
        podgen_invocation_id=str(new_id),
        podgen_attempt_index=str(index),
        podgen_parent_invocation_id=str(target_id),
    )
    return journal.prepare(
        command.run_id,
        stage,
        body,
        deepcopy(request_record(journal, target)["context"]),
        attempt_index=index,
        parent_invocation_id=target_id,
        attempt_kind=KIND,
        operation_kind="role",
        authorization=dict(
            kind=AUTHORIZATION,
            actor_id=str(journal.repo.actor_id),
            target_invocation_id=str(target_id),
            failure_event_ref=evidence.model_dump(mode="json"),
            measured_bytes=measured,
            limits=limits,
            maximum_new_attempts=1,
            **resume_authorization(journal, target),
        ),
    )


def effective_limits(journal, row, *, manifest=None):
    """An allowance follows only identical operational retries, never other stages or repairs."""
    if manifest is None:
        manifest = journal.manifest(row["run_id"])
    base = manifest.get("role_input_budget", DEFAULTS)
    if not row["attempt_index"]:
        return base.copy()
    rows = journal.attempts(row["run_id"], row["stage"])
    body, context = journal.request(row), request_record(journal, row)["context"]
    while row["attempt_index"]:
        parent = next((r for r in rows if r["invocation_id"] == row["parent_invocation_id"]), None)
        if parent is None:
            raise Conflict("input_budget_authorization_mismatch")
        if row["attempt_kind"] == KIND:
            auth = request_record(journal, row)["authorization"]
            evidence, measured = unsent_evidence(journal, parent)
            physical = evidence_target(journal, parent)
            rejected = physical[1] if physical else parent
            limits = auth.get("limits", {})
            if (
                auth.get("kind") != AUTHORIZATION
                or auth.get("actor_id") != str(journal.repo.actor_id)
                or auth.get("target_invocation_id") != str(parent["invocation_id"])
                or auth.get("failure_event_ref") != evidence.model_dump(mode="json")
                or auth.get("measured_bytes") != measured
                or auth.get("maximum_new_attempts") != 1
                or set(limits) != set(DEFAULTS)
                or any(type(v) is not int or v < base[k] for k, v in limits.items())
                or limits["visible_bytes"] < measured["total"]
                or limits["input_tokens"] < (rejected["input_tokens"] or 0)
                or context != request_record(journal, parent)["context"]
            ):
                raise Conflict("input_budget_authorization_mismatch")
            original = retry_request(journal, parent)
            if {k: v for k, v in body.items() if k != "metadata"} != {
                k: v for k, v in original.items() if k != "metadata"
            }:
                raise Conflict("input_budget_request_changed")
            return limits
        if row["attempt_kind"] not in ("credit_retry", "total_input_retry", "technical_retry"):
            break
        row = parent
        body, context = journal.request(row), request_record(journal, row)["context"]
    return base.copy()


def turn_input_policy(journal, root, *, manifest=None, ancestors=None):
    """A local allowance covers one exact turn, including credit retries of that same request."""

    manifest = manifest if manifest is not None else journal.manifest(root["run_id"])
    policy = {None: manifest.get("role_input_budget", DEFAULTS).copy()}
    for ancestor in reversed(ancestors if ancestors is not None else lineage(journal, root)):
        if ancestor["attempt_kind"] == "input_budget_retry":
            limits = effective_limits(journal, root, manifest=manifest)
            record = journal.read(
                RuntimeRef(record_kind="tool_execution", record_id=ancestor["request_record_id"])
            )
            policy[record["authorization"]["source_tool_resume"]["turn_index"]] = limits
            break
    return policy


def turn_input_limits(journal, root, turn_index):
    policy = turn_input_policy(journal, root)
    return policy.get(turn_index, policy[None])
