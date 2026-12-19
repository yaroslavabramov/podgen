"""V9 separates an episode's supported answer from the chosen final listening moment."""

from pydantic import Field

from podgen.writing.prompts.text import text as prompt_text

from .planning_roles import PlanningOutput, PlanProposal
from .roles import FullText, RoleOutput


class PlanningFinalMoment(RoleOutput):
    last_moment: FullText = Field(description=prompt_text("planning", "PlanningFinalMoment.last_moment"))
    why_end_here: FullText = Field(description=prompt_text("planning", "PlanningFinalMoment.why_end_here"))
    promises_to_close: list[FullText]


class PlanProposalV9(PlanProposal):
    ending: PlanningFinalMoment


class PlanningOutputV9(PlanningOutput):
    plan: PlanProposalV9 | None = Field(description=prompt_text("planning", "PlanningOutputV9.plan"))


def describe_plan(schema):
    from .planning_descriptions import STORY_DESCRIPTIONS

    definitions = schema["$defs"]
    for name, fields in STORY_DESCRIPTIONS.items():
        if name == "PlanningEnding":
            continue
        node = definitions["PlanProposalV9" if name == "PlanProposal" else name]
        for field, description in fields.items():
            node["properties"][field]["description"] = description
    definitions["PlanningAct"]["properties"]["prerequisite_concepts"]["description"] = prompt_text(
        "planning", "PlanningAct.prerequisite_concepts"
    )
    proposal = definitions["PlanProposalV9"]["properties"]
    proposal["working_answer"]["description"] = prompt_text("planning", "working_answer")
    proposal["main_question"]["description"] = prompt_text("planning", "main_question")
    proposal["route_summary"]["description"] = prompt_text("planning", "route_summary")


def describe_review(schema):
    properties = schema["properties"]
    properties["listener_answer"]["description"] = prompt_text("planning", "listener_answer-2")
    properties["findings"]["description"] = prompt_text("planning", "findings")
