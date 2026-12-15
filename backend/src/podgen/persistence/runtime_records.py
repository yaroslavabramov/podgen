"""One append boundary for immutable runtime records, including package and staging imports."""

from podgen.domain.canonical import canonical_bytes
from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.project_access import require_evaluation

from .database import json_text, one, query


def append_runtime(repo, tx, project, ref, payload, audience="project", *, replay=False):
    repo.authorize_project(tx, project, write=True)
    repo._lock(tx, project)
    if audience not in ("project", "evaluator"):
        raise ContractError("invalid_audience")
    if audience == "evaluator":
        require_evaluation(repo, tx, project)
    canonical_bytes(payload)
    existing = one(
        tx, "SELECT * FROM runtime_records WHERE project_id=:p AND record_id=:r", p=project, r=ref.record_id
    )
    if existing:
        if (
            not replay
            or existing["record_kind"] != ref.record_kind
            or existing["payload"] != payload
            or existing["audience"] != audience
        ):
            raise Conflict("runtime_id_reused_with_different_input")
        repo._runtime(tx, project, ref)
        return ref
    validate_runtime_inputs(repo, tx, project, payload, audience)
    query(
        tx,
        "INSERT INTO runtime_records VALUES(:p,:r,:k,CAST(:body AS json),:a)",
        p=project,
        r=ref.record_id,
        k=ref.record_kind,
        body=json_text(payload),
        a=audience,
    )
    # Ref/blob decisions cannot survive publication; locked roles are unchanged
    # within this same transaction.
    from .publication_scope import Append
    from .read_authorization import invalidate_publication_facts

    invalidate_publication_facts(repo, tx, effect=Append(runtimes=((project, ref.record_id),)))
    if audience == "evaluator":
        from .classification import classify_evaluator

        classify_evaluator(tx, project, runtime_id=ref.record_id)
    return ref


def validate_runtime_inputs(repo, tx, project, payload, audience):
    """A complete input graph per principal, scoped strictly before the INSERT."""
    from contextlib import ExitStack

    from .access_facts import access_facts
    from .read_authorization import authorized_read

    readers = [repo]
    if audience == "project" and repo.purpose != "generation":
        readers.append(repo.for_purpose("generation"))
    references = tuple(dict.fromkeys(ref for _, _, ref in walk_values(payload)))
    with ExitStack() as stack:
        for reader in readers:
            stack.enter_context(authorized_read(reader, tx))
            facts = access_facts(reader, tx)
            facts.artifacts.expand([ref.revision_id for ref in references if isinstance(ref, ArtifactRef)])
            facts.runtimes.require(
                reader, project, [ref for ref in references if isinstance(ref, RuntimeRef)]
            )
            facts.prefetch_runtime_links()
            facts.blobs.load(
                project,
                [ref.storage_key for ref in references if not isinstance(ref, (ArtifactRef, RuntimeRef))],
            )
            for linked in references:
                if isinstance(linked, ArtifactRef):
                    reader._authorize_artifact(tx, project, linked)
                elif isinstance(linked, RuntimeRef):
                    reader._runtime(tx, project, linked)
                else:
                    facts.blobs.check(project, linked, public_only=audience == "project")
