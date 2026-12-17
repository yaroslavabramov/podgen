"""Match exact local edges to live, read-required evaluation inputs."""

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.persistence.database import json_text, one

from .live import authorized_in_snapshot, decision, verify_decision

# Both dimensions are bounded. Keep lookup on the resource's owner, typed
# identity, project and exact requested set, even for generic prepared plans.
COVERED = """
SELECT ARRAY(
    SELECT wanted.ordinality
    FROM jsonb_array_elements(CAST(:wanted_refs AS jsonb)) WITH ORDINALITY AS wanted(ref,ordinality)
    WHERE EXISTS (
        SELECT 1 FROM execution_input_resources r
        WHERE r.project_id=:p AND r.owner_project_id=:p AND r.set_id=ANY(CAST(:requested_sets AS uuid[]))
          AND r.purpose='evaluation'
          AND r.resource_kind=CASE WHEN wanted.ref ? 'revision_id' THEN 'artifact' ELSE 'runtime' END
          AND r.identity=coalesce(wanted.ref->>'revision_id',wanted.ref->>'record_id')
          AND r.binding=wanted.ref
          AND r.read_required AND r.privacy_required OFFSET 0
    )
) AS covered
"""


def match_params(sets, refs):
    return dict(
        requested_sets=list(sets),
        wanted_refs=json_text([ref.model_dump(mode="json") for ref in refs]),
    )


def candidates(refs):
    # Blob reads have their own audience and byte classification checks.
    return tuple(ref for ref in refs if isinstance(ref, (ArtifactRef, RuntimeRef)))


def authorize_with_artifacts(repo, tx, project, requests, semantic, references):
    """A live decision suffices only for matching edges, never speculative data."""
    pending = [req for req in requests if not authorized_in_snapshot(repo, tx, project, req[0])]
    refs = tuple(references)
    sql, params = COVERED, dict(p=project)
    if pending:
        access, params = decision(repo, project, pending)
        sql = f"SELECT a.*,b.covered FROM ({access}) a CROSS JOIN ({COVERED}) b"
    row = one(
        tx,
        sql,
        **params,
        **match_params(semantic, refs),
    )
    if pending:
        verify_decision(repo, tx, project, pending, row)
    return {(project, refs[position - 1]) for position in row["covered"]}
