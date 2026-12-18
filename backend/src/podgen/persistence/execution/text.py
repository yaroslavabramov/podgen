"""Check that each text file belongs to the record it is read through."""

from itertools import batched

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import json_text, query
from podgen.persistence.read_authorization import read_connection

from .live import decision, verify_decision

_BINDINGS = """
SELECT requested.n, b.project_id AS owner_project_id
FROM jsonb_array_elements(CAST(:pairs AS jsonb)) WITH ORDINALITY AS requested(pair,n)
LEFT JOIN artifact_revisions a ON pair->0 ? 'revision_id' AND a.revision_id=(pair->0->>'revision_id')::uuid
JOIN blobs b ON b.project_id=coalesce(a.project_id, CAST(:p AS uuid))
    AND b.storage_key=pair->1->>'storage_key' AND b.sha256=pair->1->>'sha256'
    AND b.byte_length=(pair->1->>'byte_length')::bigint AND b.media_type=pair->1->>'media_type'
WHERE (a.revision_id IS NOT NULL AND EXISTS(
    SELECT FROM artifact_blobs s WHERE s.project_id=b.project_id AND s.storage_key=b.storage_key
    AND s.revision_id=a.revision_id))
OR (pair->0 ? 'record_id' AND EXISTS(
    SELECT FROM runtime_blob_refs r WHERE r.project_id=b.project_id AND r.storage_key=b.storage_key
    AND r.record_id=(pair->0->>'record_id')::uuid))
"""


def source_decision(repo, project, requests, source_hashes):
    return decision(repo, project, requests)


def _owners(repo, tx, project, bindings):
    bindings = tuple(dict.fromkeys(bindings))
    for reference in dict.fromkeys(reference for reference, _ in bindings):
        if isinstance(reference, ArtifactRef):
            repo._authorize_artifact(tx, project, reference)
        else:
            repo._runtime(tx, project, reference)
    owners = {}
    for group in batched(bindings, 64):
        pairs = [[item.model_dump(mode="json") for item in pair] for pair in group]
        rows = query(tx, _BINDINGS, p=project, pairs=json_text(pairs)).mappings().all()
        found = {row["n"]: row["owner_project_id"] for row in rows}
        for n, pair in enumerate(group, 1):
            if n not in found:
                raise AccessDenied()
            owners[pair] = found[n]
    return owners


def check_bindings(repo, tx, project, last_input_id, bindings, *, source_hashes=()):
    repo.authorize_project(tx, project)
    _owners(repo, tx, project, bindings)


def authorize_texts(repo, store, run_id, project, bindings):
    with read_connection(repo) as tx:
        repo.authorize_project(tx, project)
        return _owners(repo, tx, project, bindings)


def authorize_text(repo, store, run_id, project, reference, blob):
    return authorize_texts(repo, store, run_id, project, [(reference, blob)])[reference, blob]


__all__ = ["check_bindings", "authorize_texts", "authorize_text", "source_decision", "verify_decision"]
