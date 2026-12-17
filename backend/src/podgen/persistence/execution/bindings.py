"""Store the immutable references read when a source enters a writing run."""

from itertools import batched

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import json_text, query
from podgen.persistence.read_authorization import authorization_state, authorized_read


def _references(reader, tx, project, roots):
    facts = access_facts(reader, tx)
    facts.artifacts.expand(ref.revision_id for ref in roots if isinstance(ref, ArtifactRef))
    facts.runtimes.require(reader, project, [ref for ref in roots if isinstance(ref, RuntimeRef)])
    for ref in roots:
        if isinstance(ref, ArtifactRef):
            reader._authorize_artifact(tx, project, ref)
        elif isinstance(ref, RuntimeRef):
            reader._runtime(tx, project, ref)
        else:
            facts.blobs.check(project, ref)
            yield str(project), "blob", ref.storage_key, ref.model_dump(mode="json")

    # Only the typed references actually resolved above belong to the run.
    for key, row in tuple(authorization_state(reader, tx).completed.items()):
        if key[0] == "artifact":
            owner = row["project_id"]
            ref = ArtifactRef(**{k: row[k] for k in ("artifact_id", "revision_id", "kind")})
            yield str(owner), "artifact", str(ref.revision_id), ref.model_dump(mode="json")
            if owner != project:
                publication = reader._publication(tx, project, row)
                yield str(owner), "catalog", str(publication["publication_id"]), {}
            blobs = facts.artifacts.bindings[ref.revision_id]
        elif key[0] == "runtime":
            _, owner, kind, identity = key
            ref = RuntimeRef(record_id=identity, record_kind=kind)
            yield str(owner), "runtime", str(identity), ref.model_dump(mode="json")
            blobs = (
                r for r in facts.runtimes.references.get((owner, identity), ()) if isinstance(r, BlobRef)
            )
        else:
            continue
        for blob in blobs:
            binding = dict(ref=ref.model_dump(mode="json"), blob=blob.model_dump(mode="json"))
            yield str(owner), "binding", digest(binding), binding
            yield str(owner), "blob", blob.storage_key, binding["blob"]


def bind_references(repo, tx, row, additions):

    for purpose in ("generation", "evaluation"):
        roots = [r.ref for r in additions if r.purpose == purpose]
        if not roots:
            continue
        reader = repo.for_purpose(purpose)
        with authorized_read(reader, tx):
            for batch in batched(_references(reader, tx, row["project_id"], roots), 512):
                query(
                    tx,
                    """
                    INSERT INTO writing_bindings
                        (project_id,run_id,generation,owner_project_id,resource_kind,identity,binding)
                    SELECT :p,:r,:generation,(item->>0)::uuid,item->>1,item->>2,item->3
                    FROM jsonb_array_elements(CAST(:batch AS jsonb)) item
                    ON CONFLICT DO NOTHING
                """,
                    p=row["project_id"],
                    r=row["run_id"],
                    generation=row["generation"],
                    batch=json_text(batch),
                )
