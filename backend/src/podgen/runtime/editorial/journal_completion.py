"""One atomic semantic result and completion, recoverable without repeating inference."""

from uuid import UUID

from podgen.domain.errors import ContractError
from podgen.persistence.private_journal.contracts import SemanticResult


def final_response(journal, root, turn, usage):
    """A role points to the exact response of its last model turn."""
    phase = journal.publication(root)
    phase.transition(
        "response_completed",
        provider_id=turn["provider_response_id"],
        response_record_id=turn["response_record_id"],
        input_tokens=usage["input"],
        output_tokens=None if usage["unknown"] else usage["known_output"],
    )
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
    phase.semantic_result = SemanticResult(reference, payload)
    phase.transition("completed", output_ref=reference)
    return phase.commit()
