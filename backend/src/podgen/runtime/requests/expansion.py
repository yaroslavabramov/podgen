"""A new research brief on the same editable document, after required repairs."""

from podgen.writing.prompts.composition import render
from podgen.writing.revision.frame import expansion_frame

from . import source_tool_contract

KEY = "expansion_instructions"


def instructions(tools):
    body = render("author-expansion.md", sources="research")
    return source_tool_contract.instructions(body, "revise", tools)


def brief(payload):
    # Only entry points into the archive belong here. Inline evidence was
    # selected for individual corrections and would bias the next search.
    fields = (
        "output_language",
        "audience",
        "format",
        "genre",
        "assignment",
        "research_contents",
        "source_catalog",
        "research_results",
        "edit_history",
        "script",
        "revision_operation",
    )
    result = {key: payload[key] for key in fields if key in payload}
    if frame := expansion_frame(payload.get("editorial_frame")):
        result["editorial_frame"] = frame
    return result
