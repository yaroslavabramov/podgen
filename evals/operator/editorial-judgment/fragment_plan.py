"""Opt-in planning experiment. Preserve the wire plan and render it for the existing editor."""

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from unittest.mock import patch

from podgen.runtime.evaluation import manifest, planning_stage, service
from podgen.writing.prompts import composition

PROMPT = """Assemble one paper edit from the reporting for the requested running time. Select across the whole dossier before grouping material into acts. Each act's fragments are the actual encounters in listening order: give the event, detail, explanation or reflection the audience will hear. For a reported fragment supply the source label and a short verbatim, searchable passage in its original language. A reflection or connection can rely on what the listener just heard and leave the sources empty. Estimate time after choosing the fragments. Follow a promising unresolved question into the material if the telling falls short. When a necessary link is missing, use the research request. Preserve a scene's pacing where anticipation, humor or a change of perspective earns it. Write the plan in output_language."""

original_read = composition.read
original_schema = manifest.stage_schema
original_interpret = planning_stage.interpret_response


def read(path, *, historical=False):
    body = original_read(path, historical=historical)
    if path in {"planner.md", "plan-revision.md"} and not historical:
        return body + "\n\n" + PROMPT
    return body


def record(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def schema(command, materials, stage, references, **options):
    result = original_schema(command, materials, stage, references, **options)
    if stage not in {"plan", "plan-revise"}:
        return result
    act = result["$defs"]["PlanningAct"]
    source = record({"source": {"type": "string"}, "passage": {"type": "string"}})
    fragment = record(
        {"telling": {"type": "string"}, "sources": {"type": "array", "items": source}}
    )
    props = {}
    for key, value in act["properties"].items():
        if key == "intended_change_in_understanding":
            props["fragments"] = {"type": "array", "minItems": 1, "items": fragment}
        else:
            props[key] = value
    act.update(properties=props, required=list(props))
    return result


def interpret(stage, reply, *args):
    if stage not in {"plan", "plan-revise"} or not reply.get("plan"):
        return original_interpret(stage, reply, *args)
    rendered = deepcopy(reply)
    for act in rendered["plan"]["acts"]:
        lines = []
        for fragment in act.pop("fragments"):
            anchors = [f"[{s['source']}] {s['passage']}" for s in fragment["sources"]]
            lines.append("\n".join([fragment["telling"], *anchors]))
        act["intended_change_in_understanding"] = "\n\n".join(lines)
    _, persisted = original_interpret(stage, rendered, *args)
    return reply, persisted


@contextmanager
def experiment():
    """Apply to a fresh, dedicated evaluation run; use the same scope on resume."""
    with ExitStack() as edits:
        edits.enter_context(patch.object(composition, "read", read))
        edits.enter_context(patch.object(manifest, "stage_schema", schema))
        edits.enter_context(patch.object(service, "stage_schema", schema))
        edits.enter_context(
            patch.object(planning_stage, "interpret_response", interpret)
        )
        yield
