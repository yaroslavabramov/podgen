"""Frozen templates and per-request bindings of the plan editor."""

from copy import deepcopy

from ..prompts.composition import read as read_prompt
from ..revision.verification import bind_assignments
from . import BLIND, JUDGMENT, ORDINARY, POLISH
from .adjudication import INSTRUCTION
from .polish import LocalRevision
from .readings import IndependentReading, QualificationJudgment
from .recheck import _schema


def instructions(stage, normal, *, planning_contract=None):
    from ..planning_choice import SCENE_VERSION

    text = _instructions(stage, normal)
    if planning_contract == SCENE_VERSION:
        text += "\n\nAddress the separate writer notes with JSON pointers rooted at /editorial_notes."
    return text


def _instructions(stage, normal):
    def read(name):
        return read_prompt("plan-editing/" + name + ".md").strip()

    if stage == ORDINARY[0]:
        return normal + "\n\n" + read("first-reading-duration")
    if stage in BLIND:
        return read("qualifications")
    if stage == JUDGMENT[0]:
        return "\n\n".join((read("first-judgment"), read("return-standard")))
    if stage in JUDGMENT:
        return "\n\n".join((read("qualifications"), read("recheck"), INSTRUCTION, read("return-standard")))
    if stage in ORDINARY[1:]:
        return normal + "\n\n" + read("recheck")
    if stage == POLISH:
        return read("polish")
    return normal


def schema(stage, normal):
    if stage in ORDINARY[1:]:
        return _schema(normal, "ordinary", [])
    if stage in BLIND:
        return IndependentReading.model_json_schema()
    if stage in JUDGMENT:
        return QualificationJudgment.model_json_schema()
    if stage == POLISH:
        return LocalRevision.model_json_schema()
    return normal


def bind(stage, template, inputs):
    if stage in (*ORDINARY[1:], *JUDGMENT):
        ids = inputs.get("revision_check", {}).get("your_assignment_ids", [])
        result = bind_assignments(template, {"assignments": [{"id": i} for i in ids]})
        if stage in JUDGMENT:
            candidates = [c["id"] for c in inputs["independent_current_reading"]]
            result["properties"]["candidate_results"].update(
                minItems=len(candidates), maxItems=len(candidates)
            )
            if candidates:
                result["$defs"]["CandidateResult"]["properties"]["candidate_id"]["enum"] = candidates
        return result
    if stage == POLISH:
        result = deepcopy(template)
        result["$defs"]["FieldChange"]["properties"]["field"]["enum"] = list(inputs["authorized_fields"])
        return result
    return template
