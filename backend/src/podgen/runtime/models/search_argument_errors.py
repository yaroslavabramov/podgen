"""Pinned recovery for rejected search continuation arguments, never index failures."""

from podgen.writing.prompts.text import text as prompt_text

KEY = "search_argument_policy"
VERSION = "recoverable-search-result-version/1"
PAGING = prompt_text("source-tools", "search.paging_recovery")


def result(arguments):
    retry = dict(arguments, result_version=None, offset=0)
    if "aliases_of" in retry:
        retry["aliases_of"] = None
    return dict(
        error="source_search_result_version_mismatch",
        next_action=(prompt_text("source-tools", "next_action")),
        retry_arguments=retry,
    )
