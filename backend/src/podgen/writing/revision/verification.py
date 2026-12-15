"""The editor revisits an assignment against the actual before and after."""

import json
from copy import deepcopy
from difflib import SequenceMatcher
from importlib.resources import files

from podgen.domain.errors import ContractError
from podgen.writing.reading_audit.reading_models import AssignmentResult as AssignmentResult
from podgen.writing.reading_audit.reading_models import RequiredRevisionReading as RequiredRevisionReading
from podgen.writing.reading_audit.reading_models import RevisionReading as RevisionReading

KEY = "revision_verification_contract"
VERSION = "editorial-recheck/1"
TASK_VERSION = "editorial-recheck/2"
STAGES = ("reader-review-1", "reader-review-2")


def applies(stage, version):
    if version not in (None, VERSION, TASK_VERSION, "editorial-recheck/3"):
        raise ContractError("unknown_revision_verification_contract")
    if version == "editorial-recheck/3":
        return stage in (*STAGES, "reader-review-3", "fact-review-1", "fact-review-2", "fact-review-3")
    return version is not None and stage in STAGES


def feedback_model(version=VERSION):
    if version == "editorial-recheck/3":
        from ..reading_audit.schemas import AuditedReader

        return AuditedReader
    if version == VERSION:
        return RevisionReading
    if version == TASK_VERSION:
        return RequiredRevisionReading
    raise ContractError("unknown_revision_verification_contract")


def schema(version=VERSION, *, reader_schema_version=None):
    if version == "editorial-recheck/3":
        from ..reading_audit.registry import schema as audit_schema

        return audit_schema("reader-review-1")
    from ..reader_descriptions import describe_reader

    if version == VERSION:
        # Published candidate runs retain every description and property order,
        # independently of subsequent changes to the ordinary reader form.
        return json.loads(
            files(__package__).joinpath("schemas", "verification-v1.json").read_text(encoding="utf-8")
        )
    if version != TASK_VERSION:
        raise ContractError("unknown_revision_verification_contract")
    result = RevisionReading.model_json_schema()
    extra = {name: result["properties"].pop(name) for name in ("assignment_results", "effect_on_episode")}
    describe_reader(result, reader_schema_version)
    props = result["properties"]
    result["properties"] = {
        "reading_mode": props.pop("reading_mode"),
        "listener_answer": props.pop("listener_answer"),
        **extra,
        **props,
    }
    result["required"] = list(result["properties"])
    return result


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


def previous_utterances(previous, current):
    return compare_turns(previous, current)[0]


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


def comparison(previous, current, guidance):
    scopes, assignments = {}, []
    for review in guidance:
        origin = review["origin"]
        prefix = {"reader": "R", "fact": "F"}[origin]
        scope = review["revision_scope"]
        if scope["scale"] != "none":
            scopes[origin] = deepcopy(scope)
        for i, finding in enumerate(review["findings"], 1):
            assignments.append(
                dict(
                    id=f"{prefix}{i}",
                    **{
                        key: deepcopy(finding[key])
                        for key in ("anchors", "priority", "observation", "requested_change", "preserve")
                    },
                )
            )
        if scope["scale"] in ("sequence", "whole_episode") or (
            scope["scale"] != "none" and not review["findings"]
        ):
            assignments.append(dict(id=f"{prefix}0", scope=origin))
    return dict(
        previous_script_in_order=previous_utterances(previous, current),
        scopes=scopes,
        assignments=assignments,
    )
