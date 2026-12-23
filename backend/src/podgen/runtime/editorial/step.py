"""Run one role step: create its request once, call the model, validate and accept the result.

A stage supplies how to build the request and how to turn the model's reply into the
saved record. The step owns everything else: restoring a saved attempt, usage across
attempts, the provider call, rejection and repair of invalid output, and acceptance.
A resumed step uses its saved request and saved result as they are.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

from pydantic import ValidationError

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError, RunFailure
from podgen.runtime.editorial.accounting import attempt_usage, prior_attempt_usage
from podgen.runtime.editorial.profiles import stage_assignment
from podgen.runtime.editorial.workflow import RoleOutputError

INVALID = (RoleOutputError, ValidationError, ValueError, ContractError, RunFailure)


@dataclass(frozen=True)
class StageResult:
    """The accepted record of a step and the usage of all its attempts."""

    record: dict
    ref: RuntimeRef
    input_tokens: int
    output_tokens_or_reservation: int

    @property
    def output(self):
        return self.record["output"]


def _reject(journal, invocation, pending, error):
    details = (
        dict(details=error.details)
        if isinstance(error, RoleOutputError)
        else dict(code=getattr(error, "code", None) or str(error))
    )
    phase = pending or journal.publication(invocation)
    phase.event("output_validation_error", data=details)
    code = details.get("code")
    phase.transition(
        "validation_failed", failure_code=code if code and code.isidentifier() else "invalid_output"
    )
    return phase.commit()


@dataclass
class RoleStep:
    stage: str
    profile_ref: object
    prompt_ref: object
    # (profile, instructions) -> provider request body; called only for a new step.
    request: Callable
    # () -> the inputs this step is commissioned on, saved with its request.
    context: Callable
    # (invocation, role reply) -> record to accept. Raises on invalid output.
    parse: Callable
    # invocation -> repaired invocation, or None when no repair applies.
    repair: Callable | None = None
    # (invocation, raw, prior usage, profile, pending write) -> raw; pauses the run on a writer's
    # material request after committing the pending write, whose usage the pause reads.
    material: Callable | None = None
    # error -> failure code raised when output stays invalid.
    failure: Callable = lambda error: getattr(error, "code", "role_output_validation_failed")


def run(step, *, journal, gateway, generation, command, manifest, totals, guard):
    invocation, profile, prompts = stage_assignment(
        journal, generation, command, step.profile_ref, step.stage, step.prompt_ref
    )
    if invocation is None:
        body = step.request(profile, prompts[step.stage])
        invocation = journal.prepare_initial(command.run_id, step.stage, body, step.context())
    if step.repair is not None:
        invocation = step.repair(invocation) or invocation
    record = None
    while invocation["status"] != "completed":
        prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
        reply = gateway.call(
            invocation,
            profile,
            limits=command.limits,
            totals={key: totals[key] + prior[key] for key in ("input", "output")},
            guard=guard,
            manifest_snapshot=manifest,
        )
        try:
            if step.material is not None:
                text = step.material(invocation, reply.text, prior, profile, reply.pending)
                reply = replace(reply, text=text)
            record = step.parse(invocation, reply)
        except INVALID as error:
            invocation = _reject(journal, invocation, reply.pending, error)
            if step.repair is not None and (repaired := step.repair(invocation)) is not None:
                invocation = repaired
                continue
            raise RunFailure(
                step.failure(error), run_id=command.run_id, invocation_id=invocation["invocation_id"]
            ) from None
        invocation = journal.complete(record, response=reply.pending)
    if record is None:
        record = journal.output(invocation)
    prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
    used = attempt_usage(journal, invocation, profile.output_limit, manifest=manifest)
    return (
        StageResult(
            record,
            RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
            used["input"] + prior["input"],
            used["output"] + prior["output"],
        ),
        invocation,
        profile,
    )
