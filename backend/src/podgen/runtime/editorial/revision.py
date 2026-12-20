"""The addressed script revision protocol: offered targets, the edit schema and its application."""

from copy import deepcopy
from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial.continuation import offset
from podgen.writing import prompt_cache
from podgen.writing.model_policy import EXPANSIONS
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.reading_audit.scopes import select_mode
from podgen.writing.revision import terminal_cut
from podgen.writing.revision.apply import materialize
from podgen.writing.revision.assignment import history_entry, required, required_readings
from podgen.writing.revision.context import DIALOGUE_VERSION
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest
from podgen.writing.revision.contracts import VERSION as REVISION_VERSION
from podgen.writing.revision.contracts import SequenceRevision, StructuralRevision, TargetedRevision
from podgen.writing.revision.replies import offer_replies
from podgen.writing.revision.sequences import sequence_catalog
from podgen.writing.revision.targets import model_targets, target_catalog
from podgen.writing.story_views import editorial_frame


def schemas(*, prompt_cache_layout=None):
    prompt_cache.validate(prompt_cache_layout)
    result = {
        "targeted": TargetedRevision.model_json_schema(),
        "sequence": SequenceRevision.model_json_schema(),
        "structural": StructuralRevision.model_json_schema(),
    }
    # Pin field instructions with the operation they describe. Each form's
    # top-level description is reserved for its conditional assignment.
    result["targeted"]["properties"]["edits"]["description"] = prompt_text("revision", "targeted")
    result["sequence"]["properties"]["sequences"]["description"] = prompt_text("revision", "sequence")
    for mode in ("targeted", "sequence"):
        result[mode]["description"] = prompt_text("revision", "reply_to")
    result["structural"]["description"] = prompt_text("revision", "shortfall")
    if prompt_cache_layout is not None:
        for mode in ("targeted", "sequence"):
            definitions = result[mode]["$defs"]
            for model, pattern in (
                ("ReplaceText", r"^T[1-9][0-9]*$"),
                ("DeleteText", r"^T[1-9][0-9]*$"),
                ("InsertUtterances", r"^B[0-9]+$"),
            ):
                definitions[model]["properties"]["target_id"]["pattern"] = pattern
            if mode == "sequence":
                definitions["SequenceEdit"]["properties"]["range_id"]["pattern"] = r"^R[1-9][0-9]*$"
    return result


def operation(
    script,
    readings,
    version,
    *,
    revision_context_contract=None,
    final_cut=False,
    shortfall=None,
    edits_applied=False,
):
    try:
        if final_cut:
            return dict(
                mode="targeted",
                script_version=version,
                targets=[terminal_cut.offered_target(script, readings)],
                sequences=[],
                terminal_cut=terminal_cut.VERSION,
            )
        if shortfall:
            edits = not edits_applied and any(
                required(f) for review in readings.values() for f in review["findings"]
            )
            return dict(
                mode="structural",
                script_version=version,
                targets=[],
                sequences=[],
                shortfall=shortfall,
                timing_only=not edits,
            )
        readings = required_readings(readings)
        mode = select_mode(readings)
        sequences = sequence_catalog(script, readings) if mode == "sequence" else []
        targets = []
        if mode != "structural":
            targets = target_catalog(script, readings, require_targets=mode == "targeted", required_only=True)
            if revision_context_contract == DIALOGUE_VERSION:
                offer_replies(script, targets, sequences)
        return dict(mode=mode, script_version=version, targets=targets, sequences=sequences)
    except (ValueError, KeyError) as error:
        raise ContractError(str(error)) from None


def bound_schema(manifest, selection):
    if "terminal_cut" in selection:
        return deepcopy(manifest[terminal_cut.SCHEMA_KEY])
    result = deepcopy(manifest["revision_response_schemas"][selection["mode"]])
    if not selection.get("timing_only") and not any("reply_to" in target for target in selection["targets"]):
        result.pop("description", None)
    if prompt_cache.from_manifest(manifest) is not None:
        return result
    if selection["mode"] != "structural":
        if not selection["targets"]:
            result["properties"]["edits"]["maxItems"] = 0
        for model, kind in (
            ("ReplaceText", "text"),
            ("DeleteText", "text"),
            ("InsertUtterances", "boundary"),
        ):
            ids = [row["target_id"] for row in selection["targets"] if row["kind"] == kind]
            if ids:
                result["$defs"][model]["properties"]["target_id"]["enum"] = ids
        if selection["mode"] == "sequence":
            result["$defs"]["SequenceEdit"]["properties"]["range_id"]["enum"] = [
                row["range_id"] for row in selection["sequences"]
            ]
    return result


def model_operation(selection):
    view = dict(
        mode=selection["mode"],
        script_version=selection["script_version"],
        targets=model_targets(selection["targets"]),
        sequences=[
            dict(
                range_id=row["range_id"],
                first_utterance_index=row["start"],
                last_utterance_index=row["end"] - 1,
            )
            for row in selection["sequences"]
        ],
    )
    if "shortfall" in selection:
        view["phase"] = "expand" if selection["timing_only"] else "repair"
        if selection["timing_only"]:
            gap = selection["shortfall"]
            view["words_missing"] = gap["minimum_words"] - gap["current_words"]
    if "terminal_cut" in selection:
        view["constraint"] = prompt_text("revision", "constraint")
    return view


def output_model(selection):
    if "terminal_cut" in selection:
        return terminal_cut.TerminalCutRevision
    return {"targeted": TargetedRevision, "sequence": SequenceRevision, "structural": StructuralRevision}[
        selection["mode"]
    ]


def apply(
    selection, wire, *, script, composition, speakers, expected_hash, unresolved_questions=None, receipts=()
):
    payload = wire
    if "terminal_cut" in selection:
        decision = terminal_cut.TerminalCutRevision.model_validate(wire)
        if decision.decline_reason is not None:
            if digest(script) != expected_hash:
                raise ValueError("revision_source_version_mismatch")
            return (
                script,
                composition,
                dict(
                    contract=REVISION_VERSION,
                    operation=deepcopy(selection),
                    wire_output=deepcopy(wire),
                    application=dict(base_script_hash=expected_hash, decline_reason=decision.decline_reason),
                ),
            )
        payload = decision.model_dump(mode="json", exclude={"decline_reason"})
    output, state, proof = materialize(
        selection["mode"],
        payload,
        script=script,
        catalog=selection["targets"],
        speakers=speakers,
        composition=composition,
        expected_hash=expected_hash,
        sequence_catalog=selection["sequences"],
        receipts=receipts,
        shortfall=selection.get("shortfall"),
        timing_only=selection.get("timing_only", False),
    )
    if state is not None:
        questions = (
            unresolved_questions
            if unresolved_questions is not None
            else (composition or {}).get("unresolved_questions", [])
        )
        state["unresolved_questions"] = deepcopy(list(questions))
    record = dict(
        contract=REVISION_VERSION,
        operation=deepcopy(selection),
        wire_output=deepcopy(wire),
        application=proof,
    )
    return output, state, record


@dataclass(frozen=True)
class RevisionState:
    composition: dict | None
    edit_history: list

    def inputs(self, selection):
        return dict(
            revision_operation=model_operation(selection),
            composition=self.composition,
            edit_history=self.edit_history,
        )


def revision_state(journal, record):
    """Follow an outcome to the actual script once, including across a continuation."""
    visited = set()
    while record.get("contract") == "independent-reading-outcome/1":
        target = RuntimeRef.model_validate(record["script_ref"])
        if target.record_id in visited:
            raise Conflict("revision_source_cycle")
        visited.add(target.record_id)
        record = journal.read(target)
    return RevisionState(record.get("composition"), record.get("edit_history", []))


@dataclass(frozen=True)
class RevisionInvocation:
    selection: dict
    schema: dict
    script: dict
    state: RevisionState
    speakers: tuple
    unresolved_questions: list

    @property
    def model(self):
        return output_model(self.selection)

    @property
    def context(self):
        return dict(
            revision_contract=REVISION_VERSION,
            revision_operation_hash=digest(self.selection),
            revision_operation=deepcopy(self.selection),
            revision_schema_hash=digest(self.schema),
            composition_hash=digest(self.state.composition),
            unresolved_questions=deepcopy(self.unresolved_questions),
        )

    @property
    def inputs(self):
        return self.state.inputs(self.selection)

    def history_after(self, readings):
        # A post-cut expansion shares the ordinary edit's review pair. A
        # length-only pass has no new corrections either.
        if self.selection.get("timing_only"):
            return self.state.edit_history
        return [*self.state.edit_history, *history_entry(readings)]

    def apply(self, wire, *, receipts=()):
        return apply(
            self.selection,
            wire,
            script=self.script,
            composition=self.state.composition,
            speakers=self.speakers,
            expected_hash=digest(self.script),
            unresolved_questions=self.unresolved_questions,
            receipts=receipts,
        )


def prepare(
    journal,
    stage,
    manifest,
    *,
    script,
    source,
    readings,
    reading_refs,
    speakers,
    approved_plan,
    shortfall=None,
):
    if set(readings or {}) != {"reader", "fact"} or set(reading_refs or {}) != {"reader", "fact"}:
        raise Conflict("revision_readings_missing")
    expanding = stage in EXPANSIONS.values()
    if expanding and (
        not shortfall
        or EXPANSIONS.get(source.get("stage")) != stage
        or source["reading_refs"] != reading_refs
        or source["output"] != script
    ):
        raise Conflict("revision_expansion_source_mismatch")
    state = revision_state(journal, source)
    questions = (state.composition or {}).get("unresolved_questions")
    if questions is None:
        questions = editorial_frame(approved_plan)["unresolved_questions"] if approved_plan else []

    selection = operation(
        script,
        readings,
        int(stage.rsplit("-", 1)[1]) - 1 + offset(manifest),
        revision_context_contract=revision_context_from_manifest(manifest),
        shortfall=shortfall,
        edits_applied=expanding,
        final_cut=manifest["command"].get("editorial_terminal_cut", False),
    )
    return RevisionInvocation(
        selection,
        bound_schema(manifest, selection),
        script,
        state,
        tuple(speakers),
        questions,
    )
