"""Bind one writing command to its admitted documents, including restored follow-ups."""

from dataclasses import dataclass, replace
from typing import Callable

from podgen.domain.errors import ContractError
from podgen.persistence.repository import Repository
from podgen.writing.materials import load_author_materials, load_own_plan_materials

from .journal import WritingJournal


def _parents(command):
    return tuple(
        parent
        for parent in (
            command.planning_parent_run_id,
            command.editorial_parent_run_id,
            command.material_parent_run_id,
        )
        if parent is not None
    )


@dataclass(frozen=True)
class RunMaterials:
    repo: Repository
    generation: Repository
    materials_loader: Callable = load_author_materials
    material_acquirer: Callable | None = None

    @classmethod
    def for_replay(cls, repo):
        return cls(repo, Repository(repo.database, repo.objects, repo.actor_id, purpose="generation"))

    def resolver(self, command, materials, *, manifest=None):
        from podgen.research.materials.resolver import ResearchMaterialResolver

        options = dict(acquire=self.material_acquirer) if self.material_acquirer is not None else {}
        journal = WritingJournal(self.repo, command.project_id)
        if manifest is not None:
            from podgen.research.materials.report_navigation import KEY
            from podgen.runtime.requests.source_tool_contract import from_manifest

            contract = from_manifest(manifest)
            options["report_delivery"] = contract.get(KEY) if contract else None
            from podgen.research.line.pinning import from_manifest as research_backend

            options["research_backend"] = research_backend(manifest)
        return ResearchMaterialResolver(journal, materials, parent_run_ids=_parents(command), **options)

    def load(self, command):
        if command.input_contract == "editorial-role-packets/1":
            from podgen.runtime.editorial.editorial_inputs import load_editorial_materials

            if (
                command.plan_mode == "fixed-plan"
                and command.fixed_plan_input_ref is None
                and command.initial_script_ref is None
                and command.editorial_parent_run_id is None
            ):
                raise ContractError("fixed_editorial_input_required")
            materials = load_editorial_materials(
                self.generation,
                command.project_id,
                command.author_ref,
                case_id=command.case_id,
                fixed_ref=command.fixed_plan_input_ref,
            )
            if getattr(materials.packet, "contract", None) == "research-editorial-input/1":
                from podgen.research.materials.catalog import AdmissionPrefix, restore

                journal = WritingJournal(self.repo, command.project_id)
                restored = restore(journal, command.run_id, materials, parent_run_ids=_parents(command))
                materials = replace(
                    materials,
                    runtime_admissions=list(restored),
                    admission_prefix=AdmissionPrefix(command.run_id, materials.shared_ref, restored),
                )
            return materials
        loader = load_own_plan_materials if command.plan_mode == "own-plan" else self.materials_loader
        return loader(self.generation, command.project_id, command.author_ref, case_id=command.case_id)
