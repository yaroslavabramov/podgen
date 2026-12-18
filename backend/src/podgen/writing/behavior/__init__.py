"""The production writing behavior: current prompts, schemas and handoff versions."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal

from podgen.domain.errors import ContractError
from podgen.writing.projection_versions import V9
from podgen.writing.prompts import load_role
from podgen.writing.prompts.composition import read

ProfileName = Literal["production/1"]
PRODUCTION: ProfileName = "production/1"
DEFAULT: ProfileName = PRODUCTION
NAMES = (PRODUCTION,)
ROOT = files(__name__)


@dataclass(frozen=True)
class BehaviorProfile:
    name: ProfileName
    resources: Mapping
    planning_contract: str | None
    planning_duration: str | None
    selection: str | None
    revision_context: str | None
    reader_schema: str
    reading_audience_from_brief: bool
    projection: str = V9

    @property
    def fact_context(self):
        from podgen.writing.fact_context import SIGNATURE_VERSION

        return SIGNATURE_VERSION

    @property
    def fact_schema(self):
        return "fact-revision/5"

    @property
    def reading_audit(self):
        from podgen.writing.reading_audit import VERSION

        return VERSION

    @property
    def prompt_cache_layout(self):
        from podgen.writing.prompt_cache import VERSION

        return VERSION

    @property
    def planning_ending_guidance(self):
        from podgen.writing.ending_guidance import VERSION

        return VERSION

    @property
    def author_source_excerpts(self):
        from podgen.writing.source_passages import VERSION

        return VERSION

    @property
    def supplemental_research(self):
        from podgen.research.line.pinning import VERSION

        return VERSION

    @property
    def story_planning(self):
        from podgen.writing.story_planning import VERSION

        return VERSION

    @property
    def author_plan_handoff(self):
        return "approved-story/1"

    @property
    def plan_review_schema(self):
        from podgen.writing.plan_review_descriptions import PRESERVE_VERSION

        return PRESERVE_VERSION

    @property
    def verification(self):
        return "editorial-recheck/3"

    def revision_context_for(self, format):
        from podgen.writing.revision.context import DIALOGUE_VERSION

        if format == "dialogue":
            return DIALOGUE_VERSION
        return self.revision_context

    def instructions(self, role, format, *, sources="cards"):
        return load_role(role, format, sources=sources)

    def craft(self, language):
        if language.lower().replace("_", "-").split("-")[0] != "ru":
            return None
        text = read("style-reference-ru.md")
        return dict(language="ru", text=text, sha256=hashlib.sha256(text.encode()).hexdigest())

    def audience(self, assignment):
        return (
            (assignment.listener_profile or assignment.audience)
            if self.reading_audience_from_brief
            else (assignment.listener_profile or "General listeners; no prior topic knowledge is assumed.")
        )

    def validate_model(self, stage, profile):
        from podgen.writing import plan_editing

        from ..model_policy import base_stage

        kind = plan_editing.role(base_stage(stage))
        model = {
            "draft": "claude-opus-5-5",
            "revise": "claude-opus-5-5",
            "plan": "gpt-6.1-sol",
            "plan-revise": "gpt-6.1-sol",
        }.get(kind, "gpt-6.1-terra")
        from ..model_policy import validate_profile

        provider = "anthropic" if model == "claude-opus-5-5" else "openai"
        if profile.provider != provider:
            raise ContractError("behavior_model_profile_mismatch", stage)
        validate_profile(profile, "review" if stage == "anchor-repair" else stage)
        if (
            profile.model_revision_or_alias != model
            or profile.output_limit != 24576
            or profile.context_limit != 200000
            or profile.generation_parameters
            != {
                "reasoning": {"effort": "medium"},
                "text": {"verbosity": "high"},
                "store": False,
                "background": False,
            }
        ):
            raise ContractError("behavior_model_profile_mismatch", stage)


def resolve_behavior(name=None):
    if name not in (None, PRODUCTION):
        raise ContractError("unknown_writing_behavior")
    from .resources import CurrentResources

    return BehaviorProfile(
        PRODUCTION,
        CurrentResources(),
        None,
        None,
        None,
        "script-edit-assignment/3",
        "listener-experience/14",
        False,
    )
