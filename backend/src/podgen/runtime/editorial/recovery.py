"""Explicit budget authorization precedes run status mutation; other retries happen on resume."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain.errors import ContractError

from .contracts import RunFailure
from .total_input_recovery import authorize_total_input_retry
from .workflow import stages_for


@dataclass(frozen=True, kw_only=True)
class RecoveryRequest:
    """Raise a refused run budget for the exact unsent request named by the target."""

    total_input_target: UUID | None = None
    max_total_input_tokens: int | None = None
    max_total_usd: str | None = None

    @property
    def requested(self):
        return self.total_input_target is not None

    def check_completed(self, journal, command):
        return self.authorize(journal, command, guard=lambda: None, allow_create=False)

    def authorize(self, journal, command, *, guard, allow_create=True):
        target, tokens, usd = self.total_input_target, self.max_total_input_tokens, self.max_total_usd
        if (target is None) != (tokens is None and usd is None) or (tokens is not None and usd is not None):
            raise ContractError("total_input_target_and_allowance_required")
        if target is None:
            return None
        row = authorize_total_input_retry(
            journal, command, target, tokens, guard=guard, allow_create=allow_create, max_total_usd=usd
        )
        if not allow_create:
            return row
        if row["status"] in ("failed", "validation_failed", "outcome_unknown"):
            raise RunFailure(
                "total_input_retry_action_used", run_id=command.run_id, invocation_id=row["invocation_id"]
            )
        if row["status"] == "completed":
            attempts = journal.attempts_many(command.run_id, stages_for(command))
            blocked = [
                rows[-1]
                for rows in attempts.values()
                if rows and rows[-1]["status"] in ("failed", "validation_failed", "outcome_unknown")
            ]
            if blocked:
                raise RunFailure(
                    "total_input_retry_action_used",
                    run_id=command.run_id,
                    invocation_id=blocked[-1]["invocation_id"],
                )
        return row
