"""Publish an actual role result atomically with its private execution provenance."""

from itertools import batched
from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.database import one, query
from podgen.persistence.execution import live, runtime_bindings
from podgen.persistence.execution.entry_denials import ENTRY_DENIED, selected_entries_denied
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


def _sources(repo, tx, project, command, sources, references):
    """Check provenance once per bounded batch without walking unrelated manifests.

    The writer has locked membership and the run. The exact input-set FK on
    each entry identifies the live conditions to check, including ancestors.
    No alias confers access to its owner's bytes.
    """
    record = command.semantic_result.reference.record_id
    candidates = runtime_bindings.candidates(references)
    if len(candidates) > live.INPUT_BATCH:
        candidates = ()
    match = f"({runtime_bindings.COVERED})" if candidates else "NULL"
    identities = {ref.record_id for ref in references if isinstance(ref, RuntimeRef)}
    owners = {command.run_id}
    aliases, existing = {}, set()
    # The attempt projection is current after the entry insert. Return it from
    # this same snapshot, with the same privacy checks as an explicit read.
    completing = command.data.get("state", {}).get("status") == "completed"
    stage = command.semantic_result.payload.get("stage") if completing else None
    stage_attempts = "ANY(ARRAY(SELECT attempt_id FROM attempts))"
    denied = selected_entries_denied(f"e.run_id=:run AND e.attempt_id={stage_attempts}")
    for index, batch in enumerate(batched(sources, live.INPUT_BATCH)):
        row = one(
            tx,
            f"""WITH attempts AS MATERIALIZED (
              SELECT attempt_id, descriptor FROM execution_attempt_states
              WHERE :first AND project_id=:p AND run_id=:run AND stage=:stage
            ), selected AS MATERIALIZED (
              SELECT e.entry_id,e.run_id,e.input_set_id,({ENTRY_DENIED}) AS denied
              FROM execution_entries e WHERE e.project_id=:p AND e.entry_id=ANY(CAST(:ids AS uuid[]))
            )
            SELECT (SELECT count(*) FROM selected) AS found, {match} AS covered,
              (SELECT row_to_json(r) FROM runtime_records r
               WHERE :first AND r.project_id=:p AND r.record_id=:record) AS existing_record,
              ARRAY(SELECT DISTINCT run_id FROM selected) AS runs,
              ARRAY(SELECT input_set_id FROM selected UNION
                    SELECT input_set_id FROM execution_state_inputs
                    WHERE :first AND project_id=:p AND run_id=:run AND attempt_id={stage_attempts}) AS sets,
              EXISTS(SELECT FROM selected WHERE denied) OR (:first AND {denied}) AS denied,
              (SELECT descriptor FROM attempts
               ORDER BY (descriptor->>'attempt_index')::integer DESC LIMIT 1) AS descriptor,
              ARRAY(SELECT entry_id FROM semantic_execution_links
                    WHERE :first AND project_id=:p AND runtime_record_id=:record) AS linked,
              (SELECT jsonb_object_agg(v->>'record_id',jsonb_build_array(e.entry_id,v->>'record_kind'))
               FROM execution_entries e CROSS JOIN LATERAL jsonb_array_elements(e.archive_views) v
               WHERE e.project_id=:p AND e.archive_ids && CAST(:refs AS uuid[])
                 AND (v->>'record_id')::uuid=ANY(CAST(:refs AS uuid[]))) AS aliases""",
            p=project,
            ids=list(batch),
            record=record,
            run=command.run_id,
            stage=stage,
            first=index == 0,
            refs=list(identities | {record}) if index == 0 else [],
            **(runtime_bindings.match_params([command.input_set_id], candidates) if index == 0 else {}),
        )
        if row["found"] != len(batch):
            raise ContractError("semantic_execution_source_missing")
        if not owners.issuperset(row["runs"]):
            owners = set(lineage(tx, project, command.run_id))
            if not owners.issuperset(row["runs"]):
                raise ContractError("semantic_execution_source_missing")
        if row["denied"]:
            raise AccessDenied()
        live.authorize_many(repo, tx, project, [(item, False) for item in row["sets"]])
        if index == 0:
            covered = frozenset(candidates[pos - 1] for pos in row["covered"] or ())
            match = "NULL"
            existing = set(row["linked"])
            prior = row["existing_record"]
            descriptor = row["descriptor"]
            if completing and (not descriptor or descriptor["invocation_id"] != str(command.attempt_id)):
                raise ContractError("semantic_attempt_stage_mismatch")
            for alias, (entry, kind) in (row["aliases"] or {}).items():
                if UUID(alias) == record:
                    raise Conflict("semantic_result_identity_is_private_alias")
                aliases[UUID(alias)] = UUID(entry), kind
    declared = set(sources)
    if any(entry not in declared for entry, _ in aliases.values()):
        raise ContractError("semantic_execution_reference_not_bound")
    if existing and existing != declared:
        raise Conflict("semantic_execution_sources_changed")
    return aliases, Provenance(command.input_set_id, covered, () if existing else sources), prior, descriptor


def publish(repo, tx, project, command):
    """Called inside the checkpoint transaction, after its entry has been inserted."""
    result = command.semantic_result
    if result is None:
        return
    if not isinstance(result.reference, RuntimeRef) or not isinstance(result.payload, dict):
        raise ContractError("invalid_semantic_result")
    sources = tuple(result.source_entries)
    if (
        not sources
        or any(not isinstance(value, UUID) for value in sources)
        or len(set(sources)) != len(sources)
    ):
        raise ContractError("invalid_semantic_execution_sources")
    if command.entry_id not in sources:
        raise ContractError("semantic_result_missing_own_checkpoint")
    references = {ref for _, _, ref in walk_values(result.payload)}
    aliases, provenance, prior, descriptor = _sources(repo, tx, project, command, sources, references)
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
    if prior and provenance.entries:
        # An existing record acquired new ancestors. Its previous readers must
        # recompile their inputs before relying on those projections again.
        query(
            tx,
            """UPDATE execution_input_expansions x
                SET owner_versions=x.owner_versions - CAST(:owner AS text)
                FROM execution_input_resources r
                WHERE (r.project_id,r.set_id)=(x.project_id,x.set_id)
                  AND r.owner_project_id=:p AND r.resource_kind='runtime' AND r.identity=:identity""",
            owner=str(project),
            p=project,
            identity=str(result.reference.record_id),
        )
    from podgen.persistence.publication_scope import AccessChange

    # Provenance is read live. Attaching it never changes the immutable body
    # or the typed references projected at INSERT.
    invalidate_publication_facts(repo, tx, effect=AccessChange())
    return descriptor
