"""Production writing instructions, craft reference, audience and model checks."""

import hashlib

from podgen.writing.prompts import load_role
from podgen.writing.prompts.composition import read
from podgen.writing.prompts.text import text as prompt_text


def instructions(role, format, *, sources="cards"):
    return load_role(role, format, sources=sources)


def craft(language):
    if language.lower().replace("_", "-").split("-")[0] != "ru":
        return None
    text = read("style-reference-ru.md")
    return dict(language="ru", text=text, sha256=hashlib.sha256(text.encode()).hexdigest())


def audience(assignment):
    return assignment.listener_profile or prompt_text("role-views", "audience.behavior_default")


def validate_model(stage, profile):
    """Any supported provider profile may run a stage; the profile owns model and limits."""
    from ..model_policy import validate_profile

    validate_profile(profile, "reader-review" if stage == "anchor-repair" else stage)


def revision_context_for(format):
    from podgen.writing.revision.context import COMPACT_VERSION, DIALOGUE_VERSION

    return DIALOGUE_VERSION if format == "dialogue" else COMPACT_VERSION
