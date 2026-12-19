"""Planning ending intent for story-resolution/2; published shapes and /1 descriptions stay intact."""

from podgen.writing.prompts.text import text as prompt_text


def describe(schema, stage):
    if stage in ("plan", "plan-revise"):
        definitions = schema["$defs"]
        ending = definitions["PlanningFinalMoment"]["properties"]
        ending["last_moment"]["description"] = prompt_text("ending", "last_moment")
        ending["why_end_here"]["description"] = prompt_text("ending", "why_end_here")
        proposal = definitions["PlanProposalV9"]["properties"]
        proposal["working_answer"]["description"] = prompt_text("ending", "working_answer")
        proposal["route_summary"]["description"] = prompt_text("ending", "route_summary")
    elif stage.startswith("plan-review"):
        props = schema["properties"]
        props["listener_answer"]["description"] = prompt_text("ending", "listener_answer")
        props["findings"]["description"] = prompt_text("ending", "findings")
