"""Shared execution of model turns within one role."""

from dataclasses import dataclass

import podgen.runtime.editorial.accounting as accounting
import podgen.runtime.editorial.turns as model_turns
from podgen.domain.errors import RunFailure
from podgen.runtime.editorial.turns import final_response
from podgen.writing.revision.document import ScriptDocument


@dataclass(frozen=True)
class RoleReply:
    """A role's final text, uncommitted publication and optional working script."""

    text: str
    pending: model_turns.Publication | None = None
    document: ScriptDocument | None = None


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
        original_record,
        first=False,
    ):
        self.gateway = gateway
        self.root, self.profile = root, profile
        self.limits, self.totals, self.guard = limits, totals, guard
        self.manifest = manifest
        self.original_record = original_record
        self.saved = (
            {} if first else {row["turn_index"]: row for row in model_turns.rows(gateway.journal, root)}
        )
        self.usage = None

    def invoke(self, index, body, *, prefix=None, retained=None):
        # A replay may start at any saved turn. Include its predecessors once.
        if self.usage is None:
            self.usage = accounting.summarize(
                (row for n, row in self.saved.items() if n < index), self.profile.output_limit
            )
        gateway = self.gateway.for_turn(self.root, index, saved=self.saved)
        turn, phase, snapshot = gateway.journal.stage_prepare(
            body,
            original_record=self.original_record,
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
                role_record=self.original_record,
                prefix=prefix,
            )
        except RunFailure as error:
            raise RunFailure(
                error.code, run_id=self.root["run_id"], invocation_id=self.root["invocation_id"]
            ) from None
        accounting.accumulate(self.usage, self.last, self.profile.output_limit)
        return response

    def finish(self):
        return final_response(self.gateway.journal, self.root, self.last, self.usage)
