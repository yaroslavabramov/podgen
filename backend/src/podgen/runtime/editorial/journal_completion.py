"""One atomic semantic result and completion, recoverable without repeating inference."""

import json
from uuid import UUID

from podgen.domain.errors import ContractError
from podgen.persistence.private_journal.contracts import SemanticResult
from podgen.runtime.models.contracts import WireReply


def final_response(journal, root, turn, response, metadata, usage, *, archived=False):
    """The provider receipt is already durable. Stage only the logical role reply."""
    tokens = dict(
        input_tokens=usage["input"], output_tokens=None if usage["unknown"] else usage["known_output"]
    )
    phase = journal.publication(root)
    if not archived:
        final = dict(response, metadata=metadata, usage=tokens)
        phase.event(
            "source_tools_final_response",
            reply=WireReply(json.dumps(final, ensure_ascii=False, allow_nan=False).encode()),
            data=dict(
                provider_response_id=response["id"],
                turn_index=turn["turn_index"],
                turn_id=str(turn["invocation_id"]),
            ),
        )
    phase.transition("response_completed", provider_id=response["id"], **tokens)
    return phase


class StageCompletion:
    """One invocation, scoped to its caller's validation of the returned text."""

    def __init__(self, journal, invocation):
        self.journal, self.invocation = journal, invocation
        self.response = None

    def accept(self, record):
        return self.journal.complete(record, response=self.response)

    def reject(self, **details):
        phase = self.response or self.journal.publication(self.invocation)
        phase.event("output_validation_error", data=details)
        code = details.get("code")
        phase.transition(
            "validation_failed", failure_code=code if code and code.isidentifier() else "invalid_output"
        )
        return phase.commit()

    def persist(self):
        # A material request reads the saved usage before preparing its outcome.
        if self.response is not None:
            self.response.commit()
            self.response = None


def complete(journal, payload, reference, response):
    invocation = dict(
        run_id=UUID(payload["run_id"]), invocation_id=UUID(payload["invocation_id"]), stage=payload["stage"]
    )
    phase = response or journal.publication(invocation)
    if phase.journal is not journal or any(phase.root[key] != value for key, value in invocation.items()):
        raise ContractError("role_response_owner_mismatch")
    phase.semantic_result = SemanticResult(reference, payload, ())
    phase.transition("completed", output_ref=reference)
    return phase.commit()
