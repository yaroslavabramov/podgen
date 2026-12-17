"""Shared execution of model turns within one role."""

from podgen.domain.errors import RunFailure

from .. import model_turns
from ..journal_completion import final_response


class ModelTurns:
    def __init__(
        self,
        gateway,
        root,
        profile,
        *,
        limits,
        totals,
        guard,
        manifest,
        input_policy,
        original_record,
        first=False,
    ):
        self.gateway = gateway
        self.root, self.profile = root, profile
        self.limits, self.totals, self.guard = limits, totals, guard
        self.manifest = manifest
        self.policy, self.original_record = input_policy, original_record
        self.saved = (
            {} if first else {row["turn_index"]: row for row in model_turns.rows(gateway.journal, root)}
        )
        self.usage = None

    def invoke(self, index, body, *, estimated_input=None, retained=None):
        # A replay may start at any saved turn. Include its predecessors once.
        if self.usage is None:
            self.usage = model_turns.summarize(
                (row for n, row in self.saved.items() if n < index), self.profile.output_limit
            )
        gateway = self.gateway.for_turn(self.root, index, saved=self.saved)
        turn, phase, snapshot = gateway.journal.stage_prepare(
            body,
            original_record=self.original_record,
            admission_refs=getattr(self.guard, "admission_refs", lambda: [])(),
            retained=retained,
        )
        try:
            response, self.last = gateway.invoke_once(
                turn,
                self.profile,
                limits=self.limits,
                totals={k: self.totals[k] + self.usage[k] for k in ("input", "output")},
                guard=self.guard,
                full_response=True,
                prepared_phase=phase,
                request_snapshot=snapshot,
                manifest_snapshot=self.manifest,
                input_limits=self.policy.get(index, self.policy[None]),
                estimated_input=estimated_input,
            )
        except RunFailure as error:
            raise RunFailure(
                error.code, run_id=self.root["run_id"], invocation_id=self.root["invocation_id"]
            ) from None
        model_turns.accumulate(self.usage, self.last, self.profile.output_limit)
        return response

    def finish(self):
        return final_response(self.gateway.journal, self.root, self.last, self.usage)
