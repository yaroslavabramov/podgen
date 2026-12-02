"""A final author decision over a single redundancy reported by the last reader."""

from pydantic import Field, model_validator

from podgen.domain.errors import ContractError

from ..roles import FullText
from .assignment import required
from .contracts import DeleteText, TargetedRevision
from .targets import target_catalog

VERSION = "editorial-terminal-cut/1"
SCHEMA_KEY = "terminal_cut_response_schema"


class TerminalCutRevision(TargetedRevision):
    edits: list[DeleteText] = Field(
        max_length=1,
        description="Delete the offered passage only if the surviving dialogue resolves the assigned problem.",
    )
    composition_update: None
    decline_reason: FullText | None = Field(
        description="If a cut alone cannot safely resolve the assignment, return no edits and explain why."
    )

    @model_validator(mode="after")
    def verify_decision(self):
        if bool(self.edits) == (self.decline_reason is not None):
            raise ValueError("terminal_cut_requires_one_delete_or_decline")
        return self


def response_schema():
    result = TerminalCutRevision.model_json_schema()
    result["$defs"]["DeleteText"]["properties"]["target_id"]["enum"] = ["T1"]
    return result


def offered_target(script, readings):
    reader, fact = readings["reader"], readings["fact"]
    needed = [finding for finding in reader["findings"] if required(finding)]
    scope = reader["revision_scope"]
    if (
        reader["recommendation"] != "revise"
        or fact["recommendation"] != "keep"
        or any(required(finding) for finding in fact["findings"])
        or any(review["research_requests"] for review in readings.values())
        or len(needed) != 1
        or needed[0]["dimension"] != "repetition"
        or len(needed[0]["anchors"]) != 1
        or scope["scale"] != "local"
        or scope["anchors"] != needed[0]["anchors"]
        or scope["dependent_passages"]
    ):
        raise ContractError("terminal_cut_requires_one_local_repetition_finding")
    # The anchor identifies the offered range. Only the separate author decision can apply a cut.
    catalog = target_catalog(script, readings, required_only=True, include_context=False)
    target = next(row for row in catalog if row["kind"] == "text")
    if target["delete"]["text"] == script["utterances"][target["utterance_index"]]["text"]:
        raise ContractError("terminal_cut_requires_retaining_part_of_utterance")
    return target
