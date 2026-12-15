"""Shared revision verification test inputs and helpers."""


def reconstruct(comparison, current):
    result = []
    for block in comparison["previous_script_in_order"]:
        if "copy_current" in block:
            span = block["copy_current"]
            result.extend(current["utterances"][span["first"] : span["last"] + 1])
        else:
            result.extend(block["previous_turns"])
    return dict(utterances=result)
