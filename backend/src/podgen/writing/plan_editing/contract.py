"""Frozen templates and per-request bindings of the plan editor."""

from copy import deepcopy

from ..prompts.composition import read as read_prompt
from ..revision.verification import bind_assignments
from . import BLIND, ORDINARY, POLISH
from .polish import LocalRevision
from .readings import IndependentReading
from .recheck import _schema


def instructions(stage, normal):
    return _instructions(stage, normal)


def _instructions(stage, normal):
    def read(name):
        return read_prompt("plan-editing/" + name + ".md").strip()

    if stage == ORDINARY[0]:
        return normal + "\n\n" + read("first-reading-duration")
    if stage in BLIND:
        return read("qualifications")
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
    if stage == POLISH:
        return LocalRevision.model_json_schema()
    return normal


def bind(stage, template, inputs):
    if stage in ORDINARY[1:]:
        ids = inputs.get("revision_check", {}).get("your_assignment_ids", [])
        return bind_assignments(template, {"assignments": [{"id": i} for i in ids]})
    if stage == POLISH:
        result = deepcopy(template)
        result["$defs"]["FieldChange"]["properties"]["field"]["enum"] = list(inputs["authorized_fields"])
        return result
    return template
