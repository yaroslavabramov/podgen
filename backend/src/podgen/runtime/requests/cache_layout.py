"""Lossless user-data blocks: stable role context precedes each invocation's changing work."""

from podgen.runtime.models.research_cache_layout import content as research_content
from podgen.writing.model_policy import base_stage
from podgen.writing.prompt_cache import validate


def role(stage):
    return "plan-review" if stage.startswith("plan-review") else base_stage(stage)


def content(payload, stage, *, version, stable_support_ids=None):
    validate(version)
    return research_content(payload, stage, stable_support_ids=stable_support_ids)


def apply(body, payload, stage, profile, version, *, stable_support_ids=None):
    if version is None:
        return body
    body["input"] = [
        dict(
            role="user",
            content=content(payload, stage, version=version, stable_support_ids=stable_support_ids),
        )
    ]
    body["metadata"]["podgen_prompt_cache_layout"] = version
    base = role(stage)
    body["text"]["format"]["name"] = (
        "episode_script" if base in ("draft", "revise") else base.replace("-", "_")
    )
    if profile.provider == "openai":
        body["prompt_cache_options"] = {"mode": "explicit"}
    return body
