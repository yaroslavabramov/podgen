"""Bind a validated writing run once. Only intake can extend its inputs."""

from podgen.domain.errors import Conflict
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.runtime.editorial.research_inputs import ResearchMaterials


class OperationGuard:
    def __init__(self, *, journal, command, materials, checkpoint):
        self.store, self.run_id = journal.execution, command.run_id
        self.checkpoint = checkpoint
        references = (
            [materials.shared_ref]
            if isinstance(materials, ResearchMaterials)
            else [command.author_ref, *(doc.ref for doc in materials.documents)]
        )
        references.extend(
            ref
            for assignment in journal.open_stages.values()
            for ref in (assignment.model, assignment.prompt)
        )
        evaluation = [run_manifest_ref(self.run_id)]
        fixed = getattr(materials, "fixed_ref", None)
        if fixed is not None:
            # Accepted plan clearances are private to the editorial run.
            (evaluation if fixed.record_kind == "tool_execution" else references).append(fixed)
        self.store.admit_sources(
            self.run_id,
            getattr(materials, "runtime_admissions", ()),
            documents=materials.documents,
            generation=references,
            evaluation=evaluation,
        )

    def prepare_tool(self, store, run_id):
        """The bound corpus checks the sources it reads."""
        if store is not self.store or run_id != self.run_id:
            raise Conflict("source_tool_execution_binding_changed")
        self.checkpoint()

    def __call__(self):
        self.checkpoint()
        self.store.authorize_inputs(self.run_id)
        self.checkpoint()
