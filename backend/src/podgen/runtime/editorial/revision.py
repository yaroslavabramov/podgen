"""The addressed script revision protocol: offered targets, the edit schema and its application."""

from copy import deepcopy
from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.reading_audit.scopes import select_mode
from podgen.writing.revision.apply import materialize
from podgen.writing.revision.assignment import required, required_readings
from podgen.writing.revision.context import DIALOGUE_VERSION, SOLO_VERSION
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest
from podgen.writing.revision.contracts import VERSION as REVISION_VERSION
from podgen.writing.revision.contracts import SequenceRevision, StructuralRevision, TargetedRevision
from podgen.writing.revision.sequences import sequence_catalog
from podgen.writing.revision.targets import (
    development_targets,
    model_targets,
    target_catalog,
)
from podgen.writing.story_views import editorial_frame


def schemas(revision_context_contract):
    document = StructuralRevision.model_json_schema()
    if revision_context_contract == DIALOGUE_VERSION:
        return {"structural": document}
    result = {
        "targeted": TargetedRevision.model_json_schema(),
        "sequence": SequenceRevision.model_json_schema(),
        "structural": document,
    }
    result["targeted"]["properties"]["edits"]["description"] = prompt_text("revision", "targeted")
    result["sequence"]["properties"]["sequences"]["description"] = prompt_text("revision", "sequence")
    for mode in ("targeted", "sequence"):
        definitions = result[mode]["$defs"]
        for model in ("ReplaceText", "DeleteText"):
            definitions[model]["properties"]["target_id"]["pattern"] = r"^T[1-9][0-9]*$"
        definitions["InsertUtterances"]["properties"]["target_id"]["pattern"] = r"^B[0-9]+$"
        if mode == "sequence":
            definitions["SequenceEdit"]["properties"]["range_id"]["pattern"] = r"^R[1-9][0-9]*$"
    return result


def operation(
    script,
    readings,
    version,
    *,
    revision_context_contract=None,
    shortfall=None,
):
    try:
        if shortfall:
            return dict(
                mode="structural",
                script_version=version,
                targets=[],
                sequences=[],
                shortfall=shortfall,
                timing_only=not any(required(f) for review in readings.values() for f in review["findings"]),
            )
        readings = required_readings(readings)
        scope = select_mode(readings)
        sequences = sequence_catalog(script, readings) if scope == "sequence" else []
        # Dialogue always edits the document. The requested scope still controls
        # which outline and scene information the author receives.
        if revision_context_contract == DIALOGUE_VERSION:
            dependencies = [
                passage
                for review in readings.values()
                for passage in review["revision_scope"].get("dependent_passages", [])
            ]
            return dict(
                mode="structural",
                scope=scope,
                script_version=version,
                dependent_passages=dependencies,
                sequences=sequences,
                targets=[],
            )
        selection = dict(mode=scope, script_version=version, targets=[], sequences=sequences)
        if scope != "structural":
            targets = target_catalog(
                script, readings, require_targets=scope == "targeted", required_only=True
            )
            if revision_context_contract == SOLO_VERSION and version == 0:
                targets = development_targets(script, targets, sequences)
                selection["development"] = True
            selection["targets"] = targets
        return selection
    except (ValueError, KeyError) as error:
        raise ContractError(str(error)) from None


def bound_schema(manifest, selection):
    result = deepcopy(manifest["revision_response_schemas"][selection["mode"]])
    if selection.get("development"):
        target_id = result["$defs"]["ReplaceText"]["properties"]["target_id"]
        target_id["pattern"] = r"^(T[1-9][0-9]*|U[0-9]+)$"
    return result


def model_operation(selection):
    view = dict(mode=selection["mode"], script_version=selection["script_version"])
    if "scope" in selection:
        view["scope"] = selection["scope"]
    else:
        view.update(model_targets(selection["targets"], development=selection.get("development", False)))
    if selection["sequences"] or "scope" not in selection:
        view["sequences"] = [
            dict(
                range_id=row["range_id"],
                first_utterance_index=row["start"],
                last_utterance_index=row["end"] - 1,
            )
            for row in selection["sequences"]
        ]
    if dependencies := selection.get("dependent_passages"):
        view["dependent_passages"] = deepcopy(dependencies)
    if gap := selection.get("shortfall"):
        view["shortfall"] = deepcopy(gap)
    return view


def output_model(selection):
    return {"targeted": TargetedRevision, "sequence": SequenceRevision, "structural": StructuralRevision}[
        selection["mode"]
    ]


def apply(
    selection, wire, *, script, composition, speakers, expected_hash, unresolved_questions=None, receipts=()
):
    output, state, proof = materialize(
        selection["mode"],
        wire,
        script=script,
        catalog=selection["targets"],
        speakers=speakers,
        composition=composition,
        expected_hash=expected_hash,
        sequence_catalog=selection["sequences"],
        receipts=receipts,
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


def revision_inputs(selection, composition):
    return dict(revision_operation=model_operation(selection), composition=composition)


def revision_composition(journal, record):
    """Follow an outcome to the actual script once, including across a continuation."""
    visited = set()
    while record.get("contract") == "independent-reading-outcome/1":
        target = RuntimeRef.model_validate(record["script_ref"])
        if target.record_id in visited:
            raise Conflict("revision_source_cycle")
        visited.add(target.record_id)
        record = journal.read(target)
    return record.get("composition")


@dataclass(frozen=True)
class RevisionInvocation:
    selection: dict
    schema: dict
    script: dict
    composition: dict | None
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
            composition_hash=digest(self.composition),
            unresolved_questions=deepcopy(self.unresolved_questions),
        )

    @property
    def inputs(self):
        return revision_inputs(self.selection, self.composition)

    def apply(self, wire, *, receipts=()):
        return apply(
            self.selection,
            wire,
            script=self.script,
            composition=self.composition,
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
    composition = revision_composition(journal, source)
    questions = (composition or {}).get("unresolved_questions")
    if questions is None:
        questions = editorial_frame(approved_plan)["unresolved_questions"] if approved_plan else []

    selection = operation(
        script,
        readings,
        int(stage.rsplit("-", 1)[1]) - 1,
        revision_context_contract=revision_context_from_manifest(manifest),
        shortfall=shortfall,
    )
    return RevisionInvocation(
        selection,
        bound_schema(manifest, selection),
        script,
        composition,
        tuple(speakers),
        questions,
    )
