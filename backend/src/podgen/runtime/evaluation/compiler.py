"""Full, text-only, self-contained requests. No filesystem, web, tools or conversation carry-over."""

import json
from copy import deepcopy
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.runtime.models.count_request import count_request as count_request
from podgen.writing.model_policy import profile_role as profile_role
from podgen.writing.model_policy import validate_profile as validate_profile

COMPILER_VERSION = "whole-episode-baseline-a/1"


def indexed_script(output):
    return dict(
        utterances=[dict(index=index, **utterance) for index, utterance in enumerate(output["utterances"])]
    )


def compile_request(
    run_id,
    stage,
    profile,
    materials,
    instructions,
    schema,
    *,
    output_language,
    draft=None,
    feedback=None,
    own_plan=None,
):
    validate_profile(profile, stage)
    payload = {"contract": "whole-episode-baseline-a/1", "stage": stage, "author_materials": materials}
    # Manifests created before the language field was introduced retain their original wire format.
    if output_language is not None:
        payload["output_language"] = output_language
    if stage in ("review", "revise"):
        if draft is None:
            raise ContractError("draft_required")
        payload["draft"] = indexed_script(draft)
    if stage == "revise":
        if feedback is None:
            raise ContractError("full_feedback_required")
        payload["editorial_feedback"] = deepcopy(feedback)
    if own_plan is not None:
        payload.update(own_plan)
    return response_request(run_id, stage, profile, payload, instructions, schema)


def response_request(
    run_id,
    stage,
    profile,
    payload,
    instructions,
    schema,
    *,
    prompt_cache_layout=None,
    stable_support_ids=None,
    messages_tool_policy=None,
):
    validate_profile(profile, stage)
    parameters = deepcopy(profile.generation_parameters)
    text = parameters.pop("text", {})
    text["format"] = dict(
        type="json_schema",
        name="editorial_feedback"
        if stage == "review"
        else "episode_script"
        if stage in ("draft", "revise")
        else stage.replace("-", "_"),
        schema=deepcopy(schema),
        strict=True,
    )
    body = dict(
        model=profile.model_revision_or_alias,
        instructions=instructions,
        input=[
            dict(
                role="user",
                content=[
                    dict(
                        type="input_text",
                        text=json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                    )
                ],
            )
        ],
        max_output_tokens=profile.output_limit,
        text=text,
        tools=[],
        tool_choice="none",
        parallel_tool_calls=False,
        truncation="disabled",
        stream=False,
        metadata=dict(
            podgen_run_id=str(run_id),
            podgen_invocation_id=str(uuid5(run_id, "invocation:" + stage)),
            podgen_stage=stage,
            compiler_version=COMPILER_VERSION,
        ),
        **parameters,
    )
    if profile.provider == "anthropic" and messages_tool_policy is not None:
        from podgen.runtime.models.messages_tool_policy import KEY

        body["metadata"][KEY] = messages_tool_policy
    from .cache_layout import apply

    return apply(body, payload, stage, profile, prompt_cache_layout, stable_support_ids=stable_support_ids)


def materials_hash(materials):
    return digest(materials)
