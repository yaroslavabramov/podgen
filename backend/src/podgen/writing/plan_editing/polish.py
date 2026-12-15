"""One bounded planner edit. Only the identified prose fields can change."""

from copy import deepcopy

from pydantic import StrictBool, StrictStr

from ..planning_roles import _validate_target
from ..roles import FullText, RoleOutput
from . import contains_prose


class FieldChange(RoleOutput):
    field: FullText
    value: StrictStr | list[StrictStr] | None


class LocalRevision(RoleOutput):
    complete: StrictBool
    fields: list[FieldChange]
    reason: FullText


def _parts(pointer):
    return [s.replace("~1", "/").replace("~0", "~") for s in pointer[1:].split("/")]


def _get(doc, keys):
    for key in keys:
        doc = doc[int(key)] if isinstance(doc, list) else doc[key]
    return doc


def fields(candidate, tasks):
    pointers = list(dict.fromkeys(ptr for task in tasks for ptr in task["task"]["targets"]))
    # An assignment to a whole act, source reference or other structural field requires the full planner.
    locations = {}
    for ptr in pointers:
        _validate_target(candidate, ptr)
        keys = _parts(ptr)
        value = _get(candidate, keys)
        if not contains_prose(ptr) or any(
            k in ("material_refs", "act_id", "speaker_id", "scene_id", "kind", "priority") for k in keys
        ):
            return {}
        if not (isinstance(value, str) or isinstance(value, list) and all(isinstance(i, str) for i in value)):
            return {}
        if not any(ptr.startswith(parent + "/") for parent in pointers):
            locations[f"F{len(locations) + 1}"] = ptr
    return locations


def apply(candidate, locations, reply):
    edit = LocalRevision.model_validate(reply)
    if not edit.complete:
        return None
    if sorted(change.field for change in edit.fields) != sorted(locations):
        raise ValueError("plan_local_revision_field_mismatch")
    result = deepcopy(candidate)
    deletions = []
    for change in edit.fields:
        keys = _parts(locations[change.field])
        parent = _get(result, keys[:-1])
        key = int(keys[-1]) if isinstance(parent, list) else keys[-1]
        old, new = parent[key], change.value
        if new is None and isinstance(parent, list):
            deletions.append((keys[:-1], key))
        elif type(old) is type(new):
            parent[key] = new
        else:
            raise ValueError("plan_local_revision_type_mismatch")
    for keys, index in sorted(deletions, reverse=True):
        del _get(result, keys)[index]
    return result
