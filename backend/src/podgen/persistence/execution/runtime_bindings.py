"""Match local references to the immutable sources of a writing run."""

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.persistence.database import json_text

# Both dimensions are bounded. Keep lookup on the resource's owner, typed
# identity, project and exact requested set, even for generic prepared plans.
COVERED = """
SELECT ARRAY(
    SELECT wanted.ordinality
    FROM jsonb_array_elements(CAST(:wanted_refs AS jsonb)) WITH ORDINALITY AS wanted(ref,ordinality)
    WHERE EXISTS (
        SELECT 1 FROM writing_inputs r JOIN writing_inputs boundary USING(project_id,run_id)
        WHERE r.project_id=:p AND r.owner_project_id=:p AND boundary.id=ANY(CAST(:bounds_for_refs AS bigint[])) AND r.id<=boundary.id
          AND r.resource_kind=CASE WHEN wanted.ref ? 'revision_id' THEN 'artifact' ELSE 'runtime' END
          AND r.identity=coalesce(wanted.ref->>'revision_id',wanted.ref->>'record_id')
          AND r.binding=wanted.ref
    )
) AS covered
"""


def match_params(sets, refs):
    return dict(
        bounds_for_refs=list(sets),
        wanted_refs=json_text([ref.model_dump(mode="json") for ref in refs]),
    )


def candidates(refs):
    # Blob reads have their own audience and byte classification checks.
    return tuple(ref for ref in refs if isinstance(ref, (ArtifactRef, RuntimeRef)))
