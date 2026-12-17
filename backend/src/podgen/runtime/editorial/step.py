"""Save role and turn changes alongside their model-facing evidence."""

from dataclasses import replace
from uuid import uuid4

from podgen.persistence.private_journal.contracts import Step

from .publication_sources import resolve


def writing_step(phase, *, action):
    result = getattr(phase, "semantic_result", None)
    parents, objects, sources = resolve(phase)
    state = {}
    if phase.state:
        status, fields = phase.state
        state = dict(status=status, **fields)
        if "provider_id" in state:
            state["provider_response_id"] = state.pop("provider_id")
        if "output_ref" in state:
            state["output_record_id"] = str(state.pop("output_ref").record_id)
    step = Step(
        run_id=phase.run_id,
        attempt_id=phase.root["invocation_id"],
        step_id=phase.step_id,
        step_index=phase.turn_index,
        kind=phase.kind,
        operation_id=phase.operation_id or uuid4(),
        usage=phase.usage,
        remaining_before_submit=phase.remaining_before_submit,
        input_set_id=phase.journal.execution.prepare(phase.run_id)["set_id"],
        views=tuple(phase.views),
        parents=tuple(parents),
        objects=objects,
        state=state,
        physical=phase.physical,
        action=action,
    )
    if result:
        step.kind = "attempt_output"
        step.semantic_result = replace(result, source_entries=tuple(sources | {step.entry_id}))
    return step
