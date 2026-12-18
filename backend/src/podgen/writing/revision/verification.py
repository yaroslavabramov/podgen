"""The editor revisits an assignment against the actual before and after."""

from copy import deepcopy
from difflib import SequenceMatcher

from podgen.domain.errors import ContractError
from podgen.writing.reading_audit.reading_models import AssignmentResult as AssignmentResult

KEY = "revision_verification_contract"
VERSION = "editorial-recheck/3"
STAGES = ("reader-review-1", "reader-review-2")


def applies(stage, version):
    if version not in (None, VERSION):
        raise ContractError("unknown_revision_verification_contract")
    return version is not None and stage in (
        *STAGES,
        "reader-review-3",
        "fact-review-1",
        "fact-review-2",
        "fact-review-3",
    )


def bind_assignments(template, comparison, *, dialogue=False):
    result = deepcopy(template)
    ids = [order["id"] for order in comparison["assignments"]]
    field = result["properties"]["assignment_results"]
    field.update(minItems=len(ids), maxItems=len(ids))
    if dialogue:
        from ..reading_audit.descriptions import describe_dialogue

        describe_dialogue(result, comparison["assignments"])
    if ids:
        result["$defs"]["AssignmentResult"]["properties"]["assignment_id"]["enum"] = ids
    return result


def compare_turns(previous, current, *, dialogue=False):
    """Reconstruct the old script in order, sharing identical turns from the complete current script."""

    def keys(script):
        return [(row["speaker"], row["text"]) for row in script["utterances"]]

    blocks, checks = [], []
    matcher = SequenceMatcher(None, keys(previous), keys(current), autojunk=False)
    for kind, i, j, a, b in matcher.get_opcodes():
        if kind == "equal":
            blocks.append(dict(copy_current=dict(first=a, last=b - 1)))
            continue
        if i != j:
            blocks.append(dict(previous_turns=deepcopy(previous["utterances"][i:j])))
        if dialogue:
            # Include the surviving speech on both sides, even for an empty insertion/deletion span.
            checks.append(
                dict(
                    id=f"J{len(checks) + 1}",
                    origin="dialogue",
                    previous_range=[max(0, i - 1), min(len(previous["utterances"]) - 1, j)],
                    current_range=[max(0, a - 1), min(len(current["utterances"]) - 1, b)],
                )
            )
    return blocks, checks
