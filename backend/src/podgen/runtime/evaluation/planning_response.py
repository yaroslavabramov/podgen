"""Validate the exact wire answer and the complete persisted planning result."""

from podgen.writing import story_planning
from podgen.writing.plan_editing import BLIND, JUDGMENT, ORDINARY, POLISH
from podgen.writing.plan_views import candidate_view
from podgen.writing.planning_choice import from_manifest as planning_from_manifest
from podgen.writing.projection_versions import V1, manifest_version

from .plan_editing import stage as editing
from .workflow import output_model


def interpret_response(stage, reply, command, manifest, materials, references, candidate, editorial_inputs):
    wire_output = reply
    if command.plan_editorial_policy:
        wire_candidate = references.translate(candidate) if references and candidate else candidate
        wire_output = editing.interpret(stage, reply, wire_candidate, editorial_inputs)
    output = references.translate(wire_output, inbound=True) if references else wire_output
    if stage in (*BLIND, *JUDGMENT) or (stage == POLISH and output.get("complete") is False):
        return wire_output, output
    editorial = command.input_contract == "editorial-role-packets/1"
    projection = manifest_version(manifest) if editorial else V1
    model = output_model(
        stage, planning_output_contract=planning_from_manifest(manifest), projection_version=projection
    )
    wire = model.model_validate(wire_output)
    parsed = model.model_validate(output) if references else wire
    if command.plan_editorial_policy and stage in ORDINARY and parsed.decision == "revise":
        if not any(f.priority in ("blocking", "important") for f in parsed.findings):
            raise ValueError("plan_review_revision_requires_mandatory_finding")
    validate_planning(
        parsed,
        stage,
        materials.material_catalog if editorial else materials.as_payload()["material_catalog"],
        candidate,
        story_planning.speaker_labels(materials.speaker_labels, story_planning.from_manifest(manifest)),
        projection_version=projection,
    )
    return wire.model_dump(mode="json"), parsed.model_dump(mode="json")


def validate_planning(parsed, stage, catalog, candidate, speakers, *, projection_version=V1):
    if stage.startswith("plan-review"):
        from podgen.writing.planning_versions import planning_snapshot

        parsed.validate_against(
            planning_snapshot(candidate_view(candidate, projection_version=projection_version)),
            material_locators=catalog,
        )
    else:
        parsed.validate_against(material_locators=catalog, speaker_ids=speakers)
