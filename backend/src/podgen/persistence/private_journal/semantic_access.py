"""Fresh semantic provenance checks without exposing private execution bytes."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.execution.live import authorize_many


def authorize_sources(repo, tx, project, sources):
    # Source metadata and denial flags belong to RuntimeFacts' current SQL snapshot.
    # They must never enter the cross-snapshot RuntimeGraph metadata cache.
    if any(source["denied"] for source in sources):
        raise AccessDenied()
    authorize_many(repo, tx, project, [(s, False) for s in {source["input_set_id"] for source in sources}])
