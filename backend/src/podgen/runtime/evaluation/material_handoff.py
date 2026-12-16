"""A suspended tool call. Only a committed pending event can provide this cursor."""

from uuid import UUID

from podgen.domain.errors import ContractError, RunFailure


class MaterialPending(RunFailure):
    """Keep the standalone writing API's suspension code and the exact resume target."""

    def __init__(self, root, result):
        super().__init__(
            "source_material_handoff_pending",
            run_id=root["run_id"],
            invocation_id=root["invocation_id"],
        )
        self.stage = root["stage"]
        self._result = result

    def research_child(self) -> UUID:
        # A standalone tool may wait for a manual source. Only a bound
        # commission permits the episode coordinator to schedule paid work.
        if self._result.get("contract") not in ("targeted-research-handoff/1", "targeted-research-handoff/2"):
            raise ContractError("episode_research_handoff_missing")
        return UUID(self._result["child_run_id"])
