"""Fresh access checks over already frozen inputs, without reconstructing the corpus."""

from copy import deepcopy

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.runtime.editorial.research_inputs import ResearchMaterials


class OperationGuard:
    def __init__(self, *, generation, journal, command, manifest, materials, loader, checkpoint):
        self.generation, self.journal = generation, journal
        self.command, self.manifest, self.materials = command, manifest, materials
        self.loader, self.checkpoint = loader, checkpoint
        self.frozen_identity = deepcopy(self._descriptors()) if self.supports_publication_snapshot else None
        self.prepared_admissions = None
        self.prepare_inputs()

    def _descriptors(self):
        # Only the small, mutable descriptors need a snapshot. Document
        # bodies are authenticated by the reader and may be several GB.
        materials = self.materials
        return (
            materials.packet,
            materials.shared_ref,
            materials.fixed_ref,
            materials.document_bindings,
            materials.preparation,
            tuple((doc.path, doc.sha256, doc.ref) for doc in materials.documents),
        )

    def _verify_materials(self):
        if self._descriptors() != self.frozen_identity:
            raise Conflict("frozen_materials_changed")

    def admission_refs(self):
        references = []
        for admission in getattr(self.materials, "runtime_admissions", ()):
            ref = admission.catalog.get("admission_ref")
            if ref is None:
                raise Conflict("runtime_admission_reference_missing")
            references.append(RuntimeRef.model_validate(ref))
        return references

    @property
    def supports_publication_snapshot(self):
        return isinstance(self.materials, ResearchMaterials)

    def prepare_inputs(self):
        references = (
            [self.materials.shared_ref]
            if isinstance(self.materials, ResearchMaterials)
            else [self.command.author_ref, *(doc.ref for doc in self.materials.documents)]
        )
        admissions = tuple(self.admission_refs())
        # The manifest owns the profiles and prompts for the entire run.
        manifest = run_manifest_ref(self.command.run_id)
        evaluation = [manifest, *admissions]
        fixed = getattr(self.materials, "fixed_ref", None)
        if fixed is not None:
            # Native accepted plan clearances retain their evaluator audience.
            (evaluation if fixed.record_kind == "tool_execution" else references).append(fixed)
        if self.prepared_admissions != admissions:
            # Keep the exact pinned prompt and profile under generation rules.
            # Later stages extend the same cumulative set.
            if self.prepared_admissions is None:
                references.extend(
                    dict.fromkeys(
                        ref
                        for assignment in self.journal.open_stages.values()
                        for ref in (assignment.model, assignment.prompt)
                    )
                )
            self.journal.execution.prepare(self.command.run_id, generation=references, evaluation=evaluation)
            self.prepared_admissions = admissions
            for document in (*self.materials.documents, *getattr(self.materials, "runtime_admissions", ())):
                bind_text = getattr(getattr(document, "text", None), "bind_execution", None)
                if bind_text is not None:
                    bind_text(self.journal.execution, self.command.run_id)
        return self.journal.execution.last_input[self.command.run_id]

    def prepare_publication(self):
        """Validate in-memory ownership; the typed writer owns fresh SQL authorization."""
        self.checkpoint()
        if self.supports_publication_snapshot:
            self._verify_materials()
        elif digest(self.materials.as_payload()) != self.manifest["materials_hash"]:
            raise Conflict("frozen_materials_changed")
        if tuple(self.admission_refs()) != self.prepared_admissions:
            raise Conflict("execution_admissions_not_prepared")
        self.checkpoint()

    def authorize_publication(self, tx):
        self.prepare_publication()
        from podgen.persistence.execution.live import authorize

        authorize(
            self.journal.repo,
            tx,
            self.command.project_id,
            self.journal.execution.last_input[self.command.run_id],
        )

    def prepare_stage(self):
        """Verify local inputs. Attempt insertion owns the live action check."""
        self.checkpoint()
        if not self.supports_publication_snapshot:
            if digest(self.loader(self.command).as_payload()) != self.manifest["materials_hash"]:
                raise Conflict("frozen_materials_changed")
            return False
        self._verify_materials()
        self.prepare_inputs()
        return True

    def prepare_tool(self, store, run_id):
        """Only a corpus bound to these exact inputs can perform the live check itself."""
        if store is not self.journal.execution or run_id != self.command.run_id:
            raise Conflict("source_tool_execution_binding_changed")
        if self.prepare_stage():
            self.checkpoint()

    def __call__(self):
        if not self.prepare_stage():
            return
        self.journal.execution.authorize_inputs(self.command.run_id)
        self.checkpoint()
