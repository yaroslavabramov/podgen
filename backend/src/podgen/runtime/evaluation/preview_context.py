"""Resolve preview options from one archived manifest or one new behavior profile."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain.contracts.configuration import ModelProfile
from podgen.runtime.editorial.research_inputs import ResearchMaterials
from podgen.runtime.editorial.role_schema import response_schema
from podgen.writing import (
    author_plan,
    ending_guidance,
    prompt_cache,
    source_passages,
)
from podgen.writing.behavior import BehaviorProfile
from podgen.writing.craft_reference import AUTHOR_STAGES, pinned_reference
from podgen.writing.materials import AuthorMaterials
from podgen.writing.model_references import run_references
from podgen.writing.plan_review_descriptions import schema_version_from_manifest
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.planning_choice import from_manifest as planning_from_manifest
from podgen.writing.projections import CONTRACT
from podgen.writing.reading_audit.consistency import CURRENT as CONSISTENCY_VERSION
from podgen.writing.reading_audit.consistency import from_manifest as consistency_from_manifest
from podgen.writing.research_materials.schemas import adapt as research_schema
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest

from .preview_snapshot import PreviewSnapshot


@dataclass(frozen=True, kw_only=True)
class PreviewContext:
    run_id: UUID
    stage: str
    profile: ModelProfile
    materials: AuthorMaterials | ResearchMaterials
    snapshot: PreviewSnapshot | None
    behavior: BehaviorProfile | None
    projection: str
    tools: dict | None
    messages_tool_policy: str | None
    verification_pin: str | None

    def references(self):
        return run_references(self.materials, self.snapshot.manifest) if self.snapshot else None

    def cache_layout(self):
        if self.snapshot:
            return prompt_cache.from_manifest(self.snapshot.manifest)
        return prompt_cache.for_materials(self.behavior.prompt_cache_layout, self.materials)

    def revision_context(self):
        if self.snapshot:
            return revision_context_from_manifest(self.snapshot.manifest)
        return self.behavior.revision_context_for(self.materials.format)

    def role_options(self):
        snapshot, behavior = self.snapshot, self.behavior
        stage, materials = self.stage, self.materials
        handoff = author_plan.from_manifest(snapshot.manifest) if snapshot else behavior.author_plan_handoff
        excerpts = (
            source_passages.from_manifest(snapshot.manifest) if snapshot else behavior.author_source_excerpts
        )
        selection = selection_from_manifest(snapshot.manifest) if snapshot else behavior.selection
        if stage not in AUTHOR_STAGES or (
            stage.startswith("revise-") and self.revision_context() is not None
        ):
            reference = None
        elif snapshot:
            reference = pinned_reference(snapshot.manifest)
        else:
            current = behavior.craft(materials.output_language)
            reference = current["text"] if current is not None else None
        return dict(
            projection_version=self.projection,
            reference_catalog=self.references(),
            source_tool_contract=self.tools,
            messages_tool_policy=self.messages_tool_policy,
            prompt_cache_layout=self.cache_layout(),
            plan_selection_contract=selection,
            author_plan_handoff=handoff,
            author_source_excerpts=excerpts,
            craft_reference=reference,
        )

    def schema(self):
        snapshot, behavior = self.snapshot, self.behavior
        stage, materials = self.stage, self.materials
        if snapshot and stage in snapshot.manifest["response_schemas"]:
            return snapshot.manifest["response_schemas"][stage]
        planning_contract = (
            planning_from_manifest(snapshot.manifest) if snapshot else behavior.planning_contract
        )
        ending = (
            ending_guidance.from_manifest(snapshot.manifest)
            if snapshot
            else behavior.planning_ending_guidance
        )
        plan_review_version = (
            schema_version_from_manifest(snapshot.manifest) if snapshot else behavior.plan_review_schema
        )
        reader_version = (
            snapshot.manifest.get("reader_review_schema_version") if snapshot else behavior.reader_schema
        )
        fact_version = (
            snapshot.manifest.get("fact_review_schema_version") if snapshot else behavior.fact_schema
        )

        return research_schema(
            materials,
            stage,
            response_schema(
                stage,
                CONTRACT,
                projection_version=self.projection,
                planning_output_contract=planning_contract,
                plan_review_schema_version=plan_review_version,
                planning_ending_guidance=ending,
                reader_schema_version=reader_version,
                **(
                    {"revision_verification_contract": behavior.verification}
                    if behavior and behavior.verification
                    else {}
                ),
                fact_schema_version=fact_version,
                reading_audit_consistency_contract=consistency_from_manifest(snapshot.manifest)
                if snapshot
                else CONSISTENCY_VERSION
                if behavior.reading_audit
                else None,
            ),
        )
