"""Resolve preview options from one archived manifest or one new behavior profile."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain.contracts.configuration import ModelProfile
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.inputs import ResearchMaterials
from podgen.runtime.editorial.workflow import response_schema
from podgen.runtime.requests.role_request import stage_prompt
from podgen.writing import prompt_cache
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import run_references
from podgen.writing.research_materials.schemas import adapt as research_schema
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest

from .preview_snapshot import PreviewSnapshot


@dataclass(frozen=True, kw_only=True)
class PreviewContext:
    run_id: UUID
    stage: str
    profile: ModelProfile
    materials: ResearchMaterials
    snapshot: PreviewSnapshot | None
    behavior: object | None  # podgen.writing.behavior for a new preview
    tools: dict | None
    messages_tool_policy: str | None

    def references(self):
        return run_references(self.materials, self.snapshot.manifest) if self.snapshot else None

    def cache_layout(self):
        if self.snapshot:
            return prompt_cache.from_manifest(self.snapshot.manifest)
        return prompt_cache.for_materials(prompt_cache.VERSION, self.materials)

    def revision_context(self):
        if self.snapshot:
            return revision_context_from_manifest(self.snapshot.manifest)
        return self.behavior.revision_context_for(self.materials.format)

    def instructions(self, story=None):
        if self.snapshot:
            if self.snapshot.instructions is None:
                raise ContractError("preview_stage_not_pinned")
            return self.snapshot.instructions
        return stage_prompt(self.stage, self.materials, self.tools, story).body

    def role_options(self):
        options = dict(
            reference_catalog=self.references(),
            source_tool_contract=self.tools,
            messages_tool_policy=self.messages_tool_policy,
            prompt_cache_layout=self.cache_layout(),
        )
        if self.stage == "draft":
            if self.snapshot:
                options["craft_reference"] = pinned_reference(self.snapshot.manifest)
            else:
                current = self.behavior.craft(self.materials.output_language)
                options["craft_reference"] = current["text"] if current is not None else None
        return options

    def schema(self):
        snapshot = self.snapshot
        stage, materials = self.stage, self.materials
        if snapshot and stage in snapshot.manifest["response_schemas"]:
            return snapshot.manifest["response_schemas"][stage]

        return research_schema(
            materials,
            stage,
            response_schema(stage),
        )
