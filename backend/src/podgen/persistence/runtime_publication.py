"""Bounded atomic runtime publication; generic append keeps its original contract."""

from podgen.domain.canonical import canonical_bytes
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.project_access import require_evaluation

from .batch_insert import insert_rows
from .database import json_text, query
from .publication_scope import owner_for
from .runtime_records import validate_runtime_inputs

MAX_RECORDS = 64


def append_evaluation_batch(repo, tx, project, records):
    append_runtime_batch(repo, tx, project, records, audience="evaluator")


def append_runtime_batch(repo, tx, project, records, *, audience):
    """Validate the union before publishing any record, then classify the union.

    Internal references must point to an earlier record with the exact kind. Their
    external dependencies are included in the same validation. Replay is explicit;
    existing records remain subject to full input authorization.
    """
    if not records or len(records) > MAX_RECORDS:
        raise ContractError("invalid_runtime_publication_size")
    repo.authorize_project(tx, project, write=True)
    repo._lock(tx, project)
    if audience == "evaluator":
        require_evaluation(repo, tx, project)
    elif audience != "project":
        raise ContractError("invalid_audience")
    identities = {ref.record_id: ref for ref, _, _ in records}
    if len(identities) != len(records):
        raise Conflict("duplicate_runtime_publication_identity")
    existing = {
        row["record_id"]: row
        for row in query(
            tx,
            "SELECT * FROM runtime_records WHERE project_id=:p AND record_id=ANY(CAST(:ids AS uuid[]))",
            p=project,
            ids=list(identities),
        ).mappings()
    }
    external, earlier, pending = {identities[key]: None for key in existing}, set(), []
    dependencies = {}
    for ref, payload, replay in records:
        canonical_bytes(payload)
        old = existing.get(ref.record_id)
        if old and (
            not replay
            or old["record_kind"] != ref.record_kind
            or old["payload"] != payload
            or old["audience"] != audience
        ):
            raise Conflict("runtime_id_reused_with_different_input")
        dependencies[ref] = tuple(linked for _, _, linked in walk_values(payload))
        for linked in dependencies[ref]:
            if isinstance(linked, RuntimeRef) and linked.record_id in identities:
                if linked.record_id not in earlier or identities[linked.record_id] != linked:
                    raise ContractError("invalid_runtime_publication_dependency")
            else:
                external[linked] = None
        earlier.add(ref.record_id)
        if not old:
            pending.append(
                dict(
                    project_id=project,
                    record_id=ref.record_id,
                    record_kind=ref.record_kind,
                    payload=json_text(payload),
                    audience=audience,
                )
            )
    validate_runtime_inputs(repo, tx, project, external, audience)
    if not pending:
        return
    insert_rows(tx, "runtime_records", pending, json_columns=("payload",))
    # INSERT and its complete reference projection precede the append effect.
    # The classifier separately owns byte-access invalidation.
    from .publication_scope import Append
    from .read_authorization import invalidate_publication_facts

    invalidate_publication_facts(
        repo, tx, effect=Append(runtimes=tuple((project, row["record_id"]) for row in pending))
    )
    if audience == "evaluator":
        from .classification import classify_evaluator_batch

        classify_evaluator_batch(tx, project, [row["record_id"] for row in pending])
    if owner := owner_for(tx):
        for row in pending:
            ref = identities[row["record_id"]]
            owner.inserted(repo, project, ref, audience, dependencies[ref], row["payload"])
