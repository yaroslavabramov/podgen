"""Reproduce bound reviews or preview a history-free reading of the supplied plan."""

from copy import deepcopy
from dataclasses import replace

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial.plan_editing.stage import request
from podgen.runtime.editorial.source_tool_trace import commission_invocation
from podgen.writing import plan_editing, story_planning
from podgen.writing.model_references import preview_references, run_references
from podgen.writing.plan_editing import contract

from ..preview_inputs import validate_preview_inputs, validate_preview_snapshots


def attach(snapshot, journal, generation, run_id, stage):
    if not snapshot.manifest["command"].get(plan_editing.KEY) or stage not in (
        *plan_editing.DEDICATED,
        *plan_editing.ORDINARY[1:],
    ):
        return None
    invocation = journal.invocation(run_id, stage)
    if invocation is None:
        if stage in plan_editing.BLIND:
            return snapshot
        raise Conflict("preview_requires_prepared_plan_reading")
    original = commission_invocation(journal, invocation)
    saved = journal.read(RuntimeRef(record_kind="tool_execution", record_id=original["request_record_id"]))
    from podgen.domain.contracts.configuration import ModelProfile

    profile = generation.get(journal.project, ArtifactRef.model_validate(saved["context"]["profile_ref"]))
    return replace(
        snapshot,
        plan_editorial_request=journal.request(original),
        plan_editorial_candidate_hash=saved["context"]["candidate_plan_hash"],
        plan_editorial_profile=ModelProfile.model_validate(profile.payload),
    )


def preview(run_id, stage, profile, materials, snapshot, behavior, projection, inputs, policy):
    if snapshot and snapshot.plan_editorial_request is not None:
        validate_preview_inputs(stage, fixed=materials.fixed is not None, inputs=inputs)
        if (
            digest(inputs["candidate"]) != snapshot.plan_editorial_candidate_hash
            or profile != snapshot.plan_editorial_profile
        ):
            raise ContractError("preview_plan_reading_binding_mismatch")
        return deepcopy(snapshot.plan_editorial_request)
    if stage in plan_editing.BLIND:
        if snapshot and not snapshot.manifest["command"].get(plan_editing.KEY):
            raise ContractError("preview_stage_not_in_frozen_workflow")
        validate_preview_inputs(stage, fixed=materials.fixed is not None, inputs=inputs)
        story = story_planning.from_manifest(snapshot.manifest) if snapshot else behavior.story_planning
        validate_preview_snapshots(
            stage, materials, inputs, projection_version=projection, story_planning=story
        )
        refs = (
            run_references(materials, snapshot.manifest)
            if snapshot
            else preview_references(materials, projection)
        )
        instructions = (
            snapshot.instructions
            if snapshot
            else contract.instructions(stage, "", planning_contract=behavior.planning_contract)
        )
        schema = snapshot.manifest["response_schemas"][stage] if snapshot else contract.schema(stage, None)
        return request(
            run_id,
            stage,
            profile,
            materials.output_language,
            inputs["candidate"],
            instructions,
            schema,
            {},
            refs,
            policy,
        )
    if stage in (*plan_editing.JUDGMENT, plan_editing.POLISH, plan_editing.ORDINARY[-1]):
        raise ContractError("preview_requires_prepared_plan_reading")
    return None
