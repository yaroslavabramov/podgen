"""One append boundary for immutable runtime records, including package and staging imports."""

from collections.abc import Iterable
from contextlib import ExitStack
from dataclasses import dataclass
from itertools import batched
from uuid import UUID

from podgen.domain.canonical import canonical_bytes
from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.dispatch import record_intent_insert
from podgen.domain.errors import Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.project_access import EVALUATION_ROLES, LOCK_MEMBER, WRITE_ROLES, require_evaluation

from .database import json_text, one, query
from .privacy_graph import HAS_RUNTIME_CONSUMERS
from .publication_scope import owner_for


@dataclass(frozen=True)
class Provenance:
    """Sources and exact bindings selected by the journal in the current write snapshot."""

    input_set_id: UUID
    covered: frozenset[ArtifactRef | RuntimeRef]
    entries: tuple[UUID, ...]


_LINK = """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
    SELECT :project,:r,unnest(CAST(:entries AS uuid[]))"""


def _link_pages(tx, project, ref, pages):
    for page in pages:
        query(tx, _LINK, project=project, r=ref.record_id, entries=list(page))


def publish_runtime(repo, project, ref, payload, audience, *, replay):
    from .execution.inputs import publish_with_refresh

    def acquire(tx):
        row = one(
            tx,
            f"""WITH {LOCK_MEMBER}
                SELECT member.role, r.record_id, r.record_kind, r.payload, r.audience
                FROM member LEFT JOIN runtime_records r ON member.role=ANY(:roles)
                  AND r.project_id=:p AND r.record_id=:r""",
            p=project,
            actor=repo.actor_id,
            roles=list(EVALUATION_ROLES if audience == "evaluator" else WRITE_ROLES),
            r=ref.record_id,
        )
        if row is None:
            return None, None
        return {"role": row["role"]}, row if row["record_id"] is not None else None

    def write(tx, existing):
        return append_runtime(repo, tx, project, ref, payload, audience, replay=replay, existing=existing)

    return publish_with_refresh(repo, project, write, acquire=acquire)


def append_runtime(
    repo,
    tx,
    project,
    ref,
    payload,
    audience="project",
    *,
    replay=False,
    existing=...,
    provenance: Provenance | None = None,
):
    repo.authorize_project(tx, project, write=True)
    repo._lock(tx, project)
    if audience not in ("project", "evaluator"):
        raise ContractError("invalid_audience")
    if audience == "evaluator":
        require_evaluation(repo, tx, project)
    canonical_bytes(payload)
    pages = batched(provenance.entries if provenance else (), 128)
    if provenance and audience != "evaluator":
        raise ContractError("invalid_semantic_audience")
    if existing is ...:
        existing = one(
            tx,
            "SELECT * FROM runtime_records WHERE project_id=:p AND record_id=:r",
            p=project,
            r=ref.record_id,
        )
    if existing:
        if (
            not replay
            or existing["record_kind"] != ref.record_kind
            or existing["payload"] != payload
            or existing["audience"] != audience
        ):
            raise Conflict("runtime_id_reused_with_different_input")
        # A previously public record can acquire private dependencies later.
        # Replaying it must pass the same audience checks as a new publication.
        validate_runtime_inputs(repo, tx, project, (ref,), audience)
        _link_pages(tx, project, ref, pages)
        return ref
    links = tuple(linked for _, _, linked in walk_values(payload))
    pending = links
    if provenance:
        from .execution.live import authorized_in_snapshot

        if authorized_in_snapshot(repo, tx, project, provenance.input_set_id):
            pending = (link for link in links if link not in provenance.covered)
    validate_runtime_inputs(repo, tx, project, pending, audience)
    # INSERT sees pre-existing forward references under the project write fence.
    # An isolated metadata record has no bytes to classify or aliases to update.
    check_links = audience == "evaluator" and not any(isinstance(link, BlobRef) for link in links)
    entries = next(pages, ())
    body = json_text(payload)
    result = query(
        tx,
        (f"WITH linked AS ({_LINK}) " if entries else "")
        + "INSERT INTO runtime_records VALUES(:project,:r,:k,CAST(:body AS json),:a)"
        + (f" RETURNING {HAS_RUNTIME_CONSUMERS}" if check_links else ""),
        project=project,
        entries=list(entries),
        runtimes=[ref.record_id],
        r=ref.record_id,
        k=ref.record_kind,
        body=body,
        a=audience,
    )
    _link_pages(tx, project, ref, pages)
    # Ref/blob decisions cannot survive publication; locked roles are unchanged
    # within this same transaction.
    from .publication_scope import Append
    from .read_authorization import invalidate_publication_facts

    invalidate_publication_facts(repo, tx, effect=Append(runtimes=((project, ref.record_id),)))
    if audience == "evaluator" and (not check_links or result.scalar_one()):
        from .classification import classify_evaluator_batch

        classify_evaluator_batch(tx, project, [ref.record_id])
    if owner := owner_for(tx):
        owner.inserted(repo, project, ref, audience, links, body)
    record_intent_insert(tx)
    return ref


def validate_runtime_inputs(
    repo, tx, project, references: Iterable[ArtifactRef | BlobRef | RuntimeRef], audience
):
    """Check each purpose on the same typed references, retaining every binding."""
    from .access_facts import access_facts
    from .read_authorization import authorized_read

    references = tuple(dict.fromkeys(references))
    if not references:
        return
    artifacts = [ref.revision_id for ref in references if isinstance(ref, ArtifactRef)]
    runtimes = [ref for ref in references if isinstance(ref, RuntimeRef)]
    blobs = [ref.storage_key for ref in references if isinstance(ref, BlobRef)]
    readers = [repo]
    if audience == "project" and repo.purpose != "generation":
        readers.append(repo.for_purpose("generation"))
    with ExitStack() as stack:
        inputs = None
        for reader in readers:
            stack.enter_context(authorized_read(reader, tx))
            facts = access_facts(reader, tx, same_inputs_as=inputs)
            inputs = facts
            facts.artifacts.expand(artifacts)
            facts.runtimes.require(
                reader, project, runtimes, blob_keys=blobs, use_bindings=audience == "evaluator"
            )
            facts.prefetch_runtime_links()
            for linked in references:
                if isinstance(linked, ArtifactRef):
                    reader._authorize_artifact(tx, project, linked)
                elif isinstance(linked, RuntimeRef):
                    reader._runtime(tx, project, linked)
                elif isinstance(linked, BlobRef):
                    facts.blobs.check(project, linked, public_only=audience == "project")
                else:
                    raise ContractError("invalid_publication_reference")
