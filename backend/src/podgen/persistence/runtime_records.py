"""One append boundary for immutable runtime records, including package and staging imports."""

from collections.abc import Iterable

from podgen.domain.canonical import canonical_bytes
from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.dispatch import record_intent_insert
from podgen.domain.errors import Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.project_access import PRIVATE_ROLES, WRITE_ROLES, locked_member, require_private

from .database import json_text, one, query


def publish_runtime(repo, project, ref, payload, audience, *, replay):
    from .archive_authorization import archive_write

    def acquire(tx):
        row = one(
            tx,
            f"""WITH {locked_member(repo, project)}
                SELECT member.role, r.record_id, r.record_kind, r.payload, r.audience
                FROM member LEFT JOIN runtime_records r ON member.role=ANY(:roles)
                  AND r.project_id=:p AND r.record_id=:r""",
            p=project,
            actor=repo.actor_id,
            roles=list(PRIVATE_ROLES if audience == "private" else WRITE_ROLES),
            r=ref.record_id,
        )
        if row is None:
            return None, None
        return {"role": row["role"]}, row if row["record_id"] is not None else None

    def write(tx, existing):
        return append_runtime(repo, tx, project, ref, payload, audience, replay=replay, existing=existing)

    return archive_write(repo, project, write, acquire=acquire)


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
    covered: frozenset[ArtifactRef | RuntimeRef] = frozenset(),
):
    repo.authorize_project(tx, project, write=True)
    repo._lock(tx, project)
    if audience not in ("project", "private"):
        raise ContractError("invalid_audience")
    if audience == "private":
        require_private(repo, tx, project)
    canonical_bytes(payload)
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
        return ref
    links = tuple(linked for _, _, linked in walk_values(payload))
    # The journal has already matched covered references to the inputs of its step.
    validate_runtime_inputs(repo, tx, project, (link for link in links if link not in covered), audience)
    body = json_text(payload)
    query(
        tx,
        "INSERT INTO runtime_records VALUES(:project,:r,:k,CAST(:body AS json),:a)",
        project=project,
        r=ref.record_id,
        k=ref.record_kind,
        body=body,
        a=audience,
    )
    # Ref/blob decisions cannot survive publication; locked roles are unchanged
    # within this same transaction.
    from .publication_scope import AccessChange, Append
    from .read_authorization import invalidate_publication_facts

    invalidate_publication_facts(
        repo,
        tx,
        effect=AccessChange()
        if audience == "private" and any(isinstance(link, BlobRef) for link in links)
        else Append(runtimes=((project, ref.record_id),)),
    )
    record_intent_insert(tx)
    return ref


def validate_runtime_inputs(
    repo, tx, project, references: Iterable[ArtifactRef | BlobRef | RuntimeRef], audience
):
    """Check the typed references, retaining every binding."""
    from .access_facts import access_facts
    from .read_authorization import authorized_read

    references = tuple(dict.fromkeys(references))
    if not references:
        return
    artifacts = [ref.revision_id for ref in references if isinstance(ref, ArtifactRef)]
    runtimes = [ref for ref in references if isinstance(ref, RuntimeRef)]
    blobs = [ref.storage_key for ref in references if isinstance(ref, BlobRef)]
    with authorized_read(repo, tx):
        facts = access_facts(repo, tx)
        facts.artifacts.load(artifacts)
        facts.runtimes.require(repo, project, runtimes, blob_keys=blobs)
        for linked in references:
            if isinstance(linked, ArtifactRef):
                repo._authorize_artifact(tx, project, linked)
            elif isinstance(linked, RuntimeRef):
                repo._runtime(tx, project, linked)
            elif isinstance(linked, BlobRef):
                facts.blobs.check(project, linked)
            else:
                raise ContractError("invalid_publication_reference")
