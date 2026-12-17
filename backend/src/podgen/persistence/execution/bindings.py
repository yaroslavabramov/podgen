"""Store the immutable references read when a source enters a writing run."""

from itertools import batched

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import json_text, query
from podgen.persistence.read_authorization import authorized_read
from podgen.persistence.source_access import resolved_inputs


def _references(reader, tx, project, roots):
    for owner, ref in resolved_inputs(reader, tx, project, roots):
        if isinstance(ref, ArtifactRef):
            if owner != project:
                row = access_facts(reader, tx).artifacts.rows[ref.revision_id]
                publication = reader._publication(tx, project, row)
                yield str(owner), "catalog", str(publication["publication_id"]), {}
            kind, identity = "artifact", str(ref.revision_id)
        elif isinstance(ref, RuntimeRef):
            kind, identity = "runtime", str(ref.record_id)
        else:
            kind, identity = "blob", ref.storage_key
        yield str(owner), kind, identity, ref.model_dump(mode="json")


def bind_references(reader, tx, project, run_id, roots):
    last = None
    with authorized_read(reader, tx):
        for batch in batched(_references(reader, tx, project, roots), 512):
            last = (
                query(
                    tx,
                    """
                WITH added AS (
                    INSERT INTO writing_inputs(project_id,run_id,owner_project_id,resource_kind,identity,binding)
                    SELECT :p,:r,(item->>0)::uuid,item->>1,item->>2,item->3
                    FROM jsonb_array_elements(CAST(:batch AS jsonb)) item
                    ON CONFLICT DO NOTHING RETURNING id
                ) SELECT max(id) FROM added
            """,
                    p=project,
                    r=run_id,
                    batch=json_text(batch),
                ).scalar_one()
                or last
            )
    return last
