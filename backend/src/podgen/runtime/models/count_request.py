"""Provider request fields used for token counting."""

COUNT_FIELDS = {
    "model",
    "instructions",
    "input",
    "text",
    "reasoning",
    "tools",
    "tool_choice",
    "parallel_tool_calls",
    "truncation",
    "prompt_cache_options",
}


def count_request(body):
    result = {key: value for key, value in body.items() if key in COUNT_FIELDS}
    if body.get("metadata", {}).get("podgen_prompt_cache_layout") == "research-role-prefix/2":
        # Internal routing only: providers remove metadata before their native count request.
        result["metadata"] = {"podgen_prompt_cache_layout": "research-role-prefix/2"}
    from podgen.runtime.models.messages_tool_policy import KEY

    if KEY in body.get("metadata", {}):
        result.setdefault("metadata", {})[KEY] = body["metadata"][KEY]
    return result
