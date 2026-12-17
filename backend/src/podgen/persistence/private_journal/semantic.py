"""Publish an actual role result atomically with its private execution provenance."""

from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.database import one
from podgen.persistence.execution import live, runtime_bindings
from podgen.persistence.execution.entry_denials import ENTRY_DENIED
from podgen.persistence.read_authorization import invalidate_publication_facts
from podgen.persistence.runtime_records import Provenance, append_runtime

from .lineage import lineage

LOCATOR = "$podgen_execution_ref"


def _transform(value, aliases):
    if isinstance(value, dict):
        if LOCATOR in value:
            raise ContractError("reserved_execution_locator_in_semantic_input")
        if set(value) == {"record_id", "record_kind"}:
            reference = RuntimeRef.model_validate(value)
            target = aliases.get(reference.record_id)
            if target is not None:
                entry, kind = target
                if kind != reference.record_kind:
                    raise ContractError("semantic_execution_reference_kind_mismatch")
                return {LOCATOR: dict(version=3, entry=str(entry), alias=value["record_id"], kind=kind)}
        return {key: _transform(child, aliases) for key, child in value.items()}
    if isinstance(value, list):
        return [_transform(child, aliases) for child in value]
    return value


def restore_locators(value):
    """Decode only after the caller has authorized the semantic record.

    This restores the evaluator archive view, not a grant to private bytes.
    Each subsequent private read still goes through ExecutionArchiveAdapter.
    """
    if isinstance(value, dict):
        if set(value) == {LOCATOR}:
            locator = value[LOCATOR]
            if not isinstance(locator, dict) or set(locator) != {"version", "entry", "alias", "kind"}:
                raise ContractError("invalid_semantic_execution_locator")
            if locator["version"] != 3:
                raise ContractError("unsupported_semantic_execution_locator")
            UUID(locator["entry"])
            RuntimeRef(record_id=locator["alias"], record_kind=locator["kind"])
            return dict(record_id=locator["alias"], record_kind=locator["kind"])
        return {key: restore_locators(child) for key, child in value.items()}
    if isinstance(value, list):
        return [restore_locators(child) for child in value]
    return value


def _sources(repo, tx, project, command, references):
    """Resolve citations from their record IDs inside the result transaction."""
    result = command.semantic_result
    record = result.reference.record_id
    ids = {ref.record_id for ref in references if isinstance(ref, RuntimeRef)}
    candidates = runtime_bindings.candidates(references)
    completing = command.state.get("status") == "completed"
    stage = result.payload.get("stage") if completing else None
    row = one(
        tx,
        f"""
        WITH cited AS (
            SELECT record_id,entry_id,record_kind FROM writing_records
            WHERE project_id=:p AND record_id=ANY(CAST(:refs AS uuid[]))
        ), attempts AS (
            SELECT attempt_id,descriptor FROM execution_attempt_states
            WHERE project_id=:p AND run_id=:run AND stage=:stage
        ), selected AS (
            SELECT e.entry_id,e.run_id,e.last_input_id,({ENTRY_DENIED}) AS denied
            FROM execution_entries e WHERE e.project_id=:p AND (
                e.entry_id=:entry OR e.entry_id IN (SELECT entry_id FROM cited)
                OR (e.run_id=:run AND e.attempt_id IN (SELECT attempt_id FROM attempts))
            )
        )
        SELECT ({runtime_bindings.COVERED}) AS covered,
            (SELECT row_to_json(r) FROM runtime_records r
             WHERE r.project_id=:p AND r.record_id=:record) AS existing_record,
            ARRAY(SELECT DISTINCT run_id FROM selected) AS runs,
            ARRAY(SELECT DISTINCT last_input_id FROM selected) AS sets,
            EXISTS(SELECT FROM selected WHERE denied) AS denied,
            (SELECT descriptor FROM attempts ORDER BY (descriptor->>'attempt_index')::integer DESC LIMIT 1) AS descriptor,
            ARRAY(SELECT entry_id FROM semantic_execution_links
                  WHERE project_id=:p AND runtime_record_id=:record) AS linked,
            (SELECT jsonb_object_agg(record_id,jsonb_build_array(entry_id,record_kind)) FROM cited) AS aliases""",
        p=project,
        entry=command.entry_id,
        record=record,
        run=command.run_id,
        stage=stage,
        refs=list(ids | {record}),
        **runtime_bindings.match_params([command.last_input_id], candidates),
    )
    if row["denied"]:
        raise AccessDenied()
    if set(row["runs"]) - {command.run_id} and not set(row["runs"]) <= set(
        lineage(tx, project, command.run_id)
    ):
        raise ContractError("semantic_execution_source_missing")
    live.authorize_many(repo, tx, project, row["sets"])
    descriptor = row["descriptor"]
    if completing and (not descriptor or descriptor["invocation_id"] != str(command.attempt_id)):
        raise ContractError("semantic_attempt_stage_mismatch")
    aliases = {UUID(key): (UUID(entry), kind) for key, (entry, kind) in (row["aliases"] or {}).items()}
    if record in aliases:
        raise Conflict("semantic_result_identity_is_private_alias")
    entries = {command.entry_id, *(entry for entry, _ in aliases.values())}
    if row["linked"] and set(row["linked"]) != entries:
        raise Conflict("semantic_execution_sources_changed")
    covered = frozenset(candidates[pos - 1] for pos in row["covered"])
    provenance = Provenance(command.last_input_id, covered, () if row["linked"] else tuple(entries))
    return aliases, provenance, row["existing_record"], descriptor


def publish(repo, tx, project, command):
    """Called inside the checkpoint transaction, after its entry has been inserted."""
    result = command.semantic_result
    if result is None:
        return
    if not isinstance(result.reference, RuntimeRef) or not isinstance(result.payload, dict):
        raise ContractError("invalid_semantic_result")
    references = {ref for _, _, ref in walk_values(result.payload)}
    aliases, provenance, prior, descriptor = _sources(repo, tx, project, command, references)
    payload = _transform(result.payload, aliases)
    append_runtime(
        repo,
        tx,
        project,
        result.reference,
        payload,
        audience="evaluator",
        replay=True,
        existing=prior,
        provenance=provenance,
    )
    from podgen.persistence.publication_scope import AccessChange

    # Provenance is read live. Attaching it never changes the immutable body
    # or the typed references projected at INSERT.
    invalidate_publication_facts(repo, tx, effect=AccessChange())
    return descriptor
