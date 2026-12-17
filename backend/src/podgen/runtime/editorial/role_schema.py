"""Versioned model-facing semantics; persisted fields and historical schemas retain their identities."""

from podgen.writing import ending_guidance
from podgen.writing.fact_review import describe_schema as describe_fact_schema
from podgen.writing.plan_review_descriptions import describe_plan_review, validate_schema_version
from podgen.writing.planning_descriptions import describe_selected_story
from podgen.writing.planning_schema import planning_schema
from podgen.writing.projection_versions import CURRENT, V1, V2, V6, V7, V8, V9, historical, validate_version
from podgen.writing.reader_schema import describe_reader

from .reading_workflow import base_stage
from .workflow import output_model

DESCRIPTIONS = {
    "PlanProposal": {"listener_promise": "Understanding promised to this audience, with its scope."},
    "PlanningOpening": {
        "approach": "The opening's explanatory purpose and entry point; the writer chooses its spoken wording.",
        "question_to_open": "The unresolved listener question, independent of which speaker voices it.",
    },
    "PlanningTransitions": {
        "from_previous": "Inference connecting this part to what precedes it.",
        "toward_next": "Inference or unresolved need motivating the next part.",
    },
    "PlanningEnding": {
        "answer_to_deliver": "The conclusion the listener should understand, with its essential scope: planning meaning, not a ready closing speech."
    },
    "PlanningHostFunction": {
        "contribution": "Reasoning and explanatory work owned by this speaker.",
        "interaction_guidance": "How this contribution develops others' reasoning, or advances a solo explanation. Describe its purpose, not prescribed lines or a recurring reaction.",
    },
}


def response_schema(
    stage,
    input_contract,
    *,
    projection_version=CURRENT,
    reader_schema_version=None,
    fact_schema_version=None,
    planning_output_contract=None,
    revision_verification_contract=None,
    plan_review_schema_version=None,
    planning_ending_guidance=None,
    reading_audit_consistency_contract=None,
):
    from podgen.writing.reading_audit import FACT_SCHEMA, READER_SCHEMA, RECHECK_SCHEMA
    from podgen.writing.reading_audit.registry import schema as audit_schema

    if base_stage(stage) in ("reader-review", "fact-review") and (
        reader_schema_version == READER_SCHEMA
        or fact_schema_version == FACT_SCHEMA
        or revision_verification_contract == RECHECK_SCHEMA
    ):
        return audit_schema(stage, consistency_contract=reading_audit_consistency_contract)
    from podgen.writing.planning_choice import SCENE_VERSION
    from podgen.writing.revision import verification

    ending_guidance.validate(
        planning_ending_guidance, projection_version if input_contract == "editorial-role-packets/1" else V1
    )
    validate_schema_version(
        plan_review_schema_version, projection_version if input_contract == "editorial-role-packets/1" else V1
    )
    if verification.applies(stage, revision_verification_contract):
        return verification.schema(
            revision_verification_contract, reader_schema_version=reader_schema_version
        )

    from podgen.writing.planning_choice import validate as validate_planning_contract

    validate_planning_contract(
        planning_output_contract, projection_version if input_contract == "editorial-role-packets/1" else V1
    )
    schema = output_model(
        stage,
        planning_output_contract=planning_output_contract,
        reader_schema_version=reader_schema_version,
        fact_schema_version=fact_schema_version,
        projection_version=projection_version if input_contract == "editorial-role-packets/1" else V1,
    ).model_json_schema()
    if base_stage(stage) == "reader-review":
        describe_reader(schema, reader_schema_version)
    schema = planning_schema(
        schema, legacy=input_contract != "editorial-role-packets/1" or historical(projection_version)
    )
    if input_contract != "editorial-role-packets/1":
        return describe_fact_schema(schema, base_stage(stage), fact_schema_version)
    validate_version(projection_version)
    definitions = schema.get("$defs", {})
    if "PlanningAct" in definitions:
        definitions["PlanningAct"]["properties"]["act_id"]["description"] = "Short local act label."
    if "PlanningHostFunction" in definitions:
        definitions["PlanningHostFunction"]["properties"]["speaker_id"]["description"] = (
            "Exact speaker label from the assignment."
        )
    if projection_version == V1:
        return describe_fact_schema(schema, base_stage(stage), fact_schema_version)
    if projection_version not in (V1, V2) and "PlanProposal" in definitions:
        definitions["PlanProposal"]["properties"]["main_question"]["description"] = (
            "Central question of the episode for this audience; the opening may raise the same question or a local one."
        )
    for name, fields in DESCRIPTIONS.items():
        if name in definitions:
            for field, description in fields.items():
                definitions[name]["properties"][field]["description"] = description
    if stage == "review":
        schema["properties"]["listener_answer"]["description"] = (
            "Listener understanding reconstructed from the actual written speech, including its uncertainty."
        )
    elif stage.startswith("plan-review"):
        schema["properties"]["listener_answer"]["description"] = (
            "Listener understanding this proposed reasoning would enable."
        )
    if projection_version in (V6, V7, V8) and stage in ("plan", "plan-revise"):
        describe_selected_story(schema)
    if projection_version == V9 and stage in ("plan", "plan-revise"):
        from podgen.writing.planning_v9 import describe_plan

        if planning_output_contract != SCENE_VERSION:
            describe_plan(schema)
        if planning_output_contract is not None:
            from podgen.writing.planning_choice import describe_schema

            describe_schema(schema)
    if projection_version in (V8, V9) and stage.startswith("plan-review"):
        describe_plan_review(schema, version=plan_review_schema_version)
        if projection_version == V9:
            from podgen.writing.planning_v9 import describe_review

            if planning_output_contract == SCENE_VERSION:
                schema["properties"]["listener_answer"]["description"] = (
                    "The listener's experience reconstructed from the developments in order, from the opening through the last scene."
                )
            else:
                describe_review(schema)
    ending_guidance.describe(schema, stage, planning_ending_guidance)
    return describe_fact_schema(schema, base_stage(stage), fact_schema_version)


def stage_schema(command, materials, stage, references, **options):
    """Manifest creation and recovery must compile identical schema templates."""
    from podgen.writing import plan_editing
    from podgen.writing.model_references import bind_schema
    from podgen.writing.plan_editing import contract
    from podgen.writing.research_materials.schemas import adapt

    if command.plan_editorial_policy and stage in plan_editing.DEDICATED:
        return contract.schema(stage, None)
    role = plan_editing.role(stage) if command.plan_editorial_policy else stage
    base = bind_schema(
        adapt(materials, stage, response_schema(role, command.input_contract, **options)), references
    )
    return contract.schema(stage, base) if command.plan_editorial_policy else base
