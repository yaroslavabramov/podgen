"""Editable current Markdown composition; immutable history is a separate namespace."""

from dataclasses import dataclass
from typing import Literal

from . import composition

Stage = Literal["draft", "review", "revise", "plan", "plan-review", "plan-revise"]
Format = Literal["solo", "dialogue"]


@dataclass(frozen=True)
class RoleInstructions:
    version: str
    body: str


def load_role(role, format="solo", *, sources="cards"):
    text = composition.body(role, format, sources=sources)
    return RoleInstructions(composition.identity(role, text), text)


def load_instruction_set(format: Format, *, include_planning=False):
    stages = (
        ("draft", "review", "revise", "plan", "plan-review", "plan-revise")
        if include_planning
        else ("draft", "review", "revise")
    )
    return {stage: load_role(stage, format) for stage in stages}


def load_anchor_repair_instructions():
    return load_role("anchor-repair")


def role_instructions(stage: Stage, format: Format):
    return load_role(stage, format).body


def load_reading_instructions(stage):
    if stage not in (
        "reader-review",
        "fact-review",
        "dual-revise",
        "revision-verification",
        "fact-verification",
    ):
        raise ValueError("unknown_reading_prompt")
    return load_role(stage)
