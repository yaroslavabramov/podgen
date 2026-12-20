"""A new research brief on the same editable document, after required repairs."""

from podgen.writing.prompts.composition import render

from . import source_tool_contract

KEY = "expansion_instructions"


def instructions(tools):
    body = render("author-expansion.md", sources="research")
    return source_tool_contract.instructions(body, "revise", tools)


def brief(payload, *, script, operation):
    # Only entry points into the archive belong here. Inline evidence was
    # selected for individual corrections and would bias the next search.
    fields = (
        "output_language",
        "audience",
        "format",
        "genre",
        "assignment",
        "editorial_frame",
        "accepted_editorial_decisions",
        "prior_edits",
        "research_contents",
        "source_catalog",
        "research_results",
    )
    return {
        **{key: payload[key] for key in fields if key in payload},
        "script": script,
        "revision_operation": operation,
    }
